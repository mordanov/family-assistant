import asyncio
import ipaddress
import json
import re
import socket
from collections.abc import AsyncIterable, Awaitable, Callable, Iterable, Sequence
from dataclasses import dataclass
from html.parser import HTMLParser
from inspect import isawaitable
from urllib.parse import parse_qsl, urljoin, urlsplit, urlunsplit

import httpcore
import httpx

from app.domains.recipes.contracts import Ingredient

MAX_RECIPE_RESPONSE_BYTES = 1_048_576
MAX_RECIPE_REDIRECTS = 5
FETCH_TIMEOUT_SECONDS = 10.0
ALLOWED_CONTENT_TYPES = {"application/ld+json", "application/xhtml+xml", "text/html", "text/plain"}
SENSITIVE_QUERY_NAMES = {
    "access_token",
    "api_key",
    "auth",
    "authorization",
    "key",
    "password",
    "secret",
    "signature",
    "sig",
    "token",
}
Resolver = Callable[[str], Sequence[str] | Awaitable[Sequence[str]]]
SocketOption = (
    tuple[int, int, int] | tuple[int, int, bytes | bytearray] | tuple[int, int, None, int]
)


class RecipeFetchError(Exception):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


@dataclass(frozen=True, slots=True)
class FetchedRecipePage:
    url: str
    content_type: str
    body: bytes


@dataclass(frozen=True, slots=True)
class RecipeFacts:
    title: str | None
    description: str | None
    ingredients: list[Ingredient]
    instructions: list[str]
    preparation_minutes: int | None
    cooking_minutes: int | None
    categories: list[str]
    attribution: str | None

    @property
    def missing_fields(self) -> tuple[str, ...]:
        missing = []
        if not self.title:
            missing.append("title")
        if not self.ingredients:
            missing.append("ingredients")
        if not self.instructions:
            missing.append("instructions")
        return tuple(missing)


async def _resolve_host(host: str) -> Sequence[str]:
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        loop = asyncio.get_running_loop()
        try:
            records = await loop.getaddrinfo(host, None, type=socket.SOCK_STREAM)
        except OSError as exc:
            raise RecipeFetchError("dns_resolution_failed") from exc
        return [str(record[4][0]) for record in records]
    return [str(literal)]


async def _public_addresses(host: str, resolver: Resolver) -> list[str]:
    try:
        resolved = resolver(host)
        values = await resolved if isawaitable(resolved) else resolved
        addresses = [ipaddress.ip_address(value) for value in values]
    except RecipeFetchError:
        raise
    except (OSError, ValueError, TypeError) as exc:
        raise RecipeFetchError("dns_resolution_failed") from exc
    if not addresses or any(not address.is_global for address in addresses):
        raise RecipeFetchError("unsafe_address")
    return [str(address) for address in addresses]


def _validate_url(value: str) -> tuple[str, str, int]:
    try:
        parsed = urlsplit(value)
        host = parsed.hostname
        port = parsed.port
    except ValueError as exc:
        raise RecipeFetchError("invalid_url") from exc
    if parsed.scheme not in {"http", "https"} or not host:
        raise RecipeFetchError("invalid_url")
    if parsed.username is not None or parsed.password is not None:
        raise RecipeFetchError("credentials_in_url")
    if any(key.casefold() in SENSITIVE_QUERY_NAMES for key, _ in parse_qsl(parsed.query)):
        raise RecipeFetchError("credentials_in_url")
    port = port or (443 if parsed.scheme == "https" else 80)
    if not 1 <= port <= 65535:
        raise RecipeFetchError("invalid_url")
    clean_url = urlunsplit((parsed.scheme, parsed.netloc, parsed.path or "/", parsed.query, ""))
    return clean_url, host.encode("idna").decode("ascii"), port


class _PublicNetworkBackend(httpcore.AsyncNetworkBackend):
    def __init__(self, resolver: Resolver) -> None:
        self._resolver = resolver
        self._backend = httpcore.AnyIOBackend()

    async def connect_tcp(  # noqa: ASYNC109
        self,
        host: str,
        port: int,
        timeout: float | None = None,  # noqa: ASYNC109
        local_address: str | None = None,
        socket_options: Iterable[SocketOption] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        addresses = await _public_addresses(host, self._resolver)
        return await self._backend.connect_tcp(
            addresses[0],
            port,
            timeout=timeout,
            local_address=local_address,
            socket_options=socket_options,
        )

    async def connect_unix_socket(  # noqa: ASYNC109
        self,
        path: str,
        timeout: float | None = None,  # noqa: ASYNC109
        socket_options: Iterable[SocketOption] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        raise httpcore.UnsupportedProtocol("Unix sockets are not supported for recipe URLs")

    async def sleep(self, seconds: float) -> None:
        await self._backend.sleep(seconds)


class _PinnedHttpTransport(httpx.AsyncBaseTransport):
    def __init__(self, resolver: Resolver) -> None:
        self._pool = httpcore.AsyncConnectionPool(
            network_backend=_PublicNetworkBackend(resolver),
            max_connections=1,
            max_keepalive_connections=0,
            retries=0,
        )

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        core_request = httpcore.Request(
            request.method,
            str(request.url),
            headers=request.headers.raw,
            content=b"",
            extensions=request.extensions,
        )
        response = await self._pool.handle_async_request(core_request)
        body = bytearray()
        try:
            if isinstance(response.stream, AsyncIterable):
                async for chunk in response.stream:
                    body.extend(chunk)
                    if len(body) > MAX_RECIPE_RESPONSE_BYTES:
                        raise RecipeFetchError("response_too_large")
            else:
                for chunk in response.stream:
                    body.extend(chunk)
                    if len(body) > MAX_RECIPE_RESPONSE_BYTES:
                        raise RecipeFetchError("response_too_large")
        finally:
            await response.aclose()
        return httpx.Response(
            status_code=response.status,
            headers=response.headers,
            content=bytes(body),
            request=request,
            extensions=response.extensions,
        )

    async def aclose(self) -> None:
        await self._pool.aclose()


async def fetch_recipe_page(
    url: str,
    *,
    resolver: Resolver = _resolve_host,
    transport: httpx.AsyncBaseTransport | None = None,
) -> FetchedRecipePage:
    current = url
    request_transport = transport or _PinnedHttpTransport(resolver)
    try:
        async with httpx.AsyncClient(
            transport=request_transport,
            timeout=httpx.Timeout(FETCH_TIMEOUT_SECONDS),
            follow_redirects=False,
            trust_env=False,
        ) as client:
            for redirect_count in range(MAX_RECIPE_REDIRECTS + 1):
                current, host, _ = _validate_url(current)
                await _public_addresses(host, resolver)
                async with client.stream(
                    "GET",
                    current,
                    headers={"Accept": "text/html, application/xhtml+xml, application/ld+json"},
                ) as response:
                    if response.status_code in {301, 302, 303, 307, 308}:
                        location = response.headers.get("location")
                        if not location or redirect_count == MAX_RECIPE_REDIRECTS:
                            raise RecipeFetchError("redirect_limit")
                        current = urljoin(current, location)
                        continue
                    if not response.is_success:
                        raise RecipeFetchError("upstream_rejected")
                    content_type = (
                        response.headers.get("content-type", "").split(";", 1)[0].strip().casefold()
                    )
                    if content_type not in ALLOWED_CONTENT_TYPES:
                        raise RecipeFetchError("unsupported_content_type")
                    content_length = response.headers.get("content-length")
                    if content_length and int(content_length) > MAX_RECIPE_RESPONSE_BYTES:
                        raise RecipeFetchError("response_too_large")
                    body = bytearray()
                    async for chunk in response.aiter_bytes():
                        body.extend(chunk)
                        if len(body) > MAX_RECIPE_RESPONSE_BYTES:
                            raise RecipeFetchError("response_too_large")
                    return FetchedRecipePage(current, content_type, bytes(body))
    except RecipeFetchError:
        raise
    except (httpx.TimeoutException, httpcore.TimeoutException) as exc:
        raise RecipeFetchError("timeout") from exc
    except (httpx.HTTPError, httpcore.NetworkError, OSError) as exc:
        raise RecipeFetchError("network_error") from exc
    raise RecipeFetchError("redirect_limit")


class _JsonLdParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._inside = False
        self._chunks: list[str] = []
        self.documents: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.casefold() != "script":
            return
        attributes = dict(attrs)
        if (attributes.get("type") or "").casefold() == "application/ld+json":
            self._inside = True
            self._chunks = []

    def handle_data(self, data: str) -> None:
        if self._inside:
            self._chunks.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag.casefold() == "script" and self._inside:
            self.documents.append("".join(self._chunks))
            self._inside = False


def _is_recipe(value: object) -> bool:
    if not isinstance(value, dict):
        return False
    types = value.get("@type")
    return "Recipe" in (types if isinstance(types, list) else [types])


def _find_recipe(value: object) -> dict[str, object] | None:
    if _is_recipe(value):
        return value  # type: ignore[return-value]
    if isinstance(value, dict):
        for key in ("@graph", "mainEntity", "itemListElement"):
            result = _find_recipe(value.get(key))
            if result is not None:
                return result
    if isinstance(value, list):
        for item in value:
            result = _find_recipe(item)
            if result is not None:
                return result
    return None


def _strings(value: object) -> list[str]:
    if isinstance(value, str):
        return [value.strip()] if value.strip() else []
    if isinstance(value, list):
        return [item for value_item in value for item in _strings(value_item)]
    if isinstance(value, dict):
        return _strings(value.get("text") or value.get("name"))
    return []


def _duration_minutes(value: object) -> int | None:
    if not isinstance(value, str):
        return None
    match = re.fullmatch(r"P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?)?", value)
    if not match:
        return None
    days, hours, minutes = (int(part or 0) for part in match.groups())
    return days * 24 * 60 + hours * 60 + minutes


def _attribution(value: object) -> str | None:
    names = _strings(value)
    return ", ".join(names) if names else None


def extract_recipe_facts(page: FetchedRecipePage) -> RecipeFacts:
    documents: list[object] = []
    try:
        decoded = json.loads(page.body)
    except (UnicodeDecodeError, json.JSONDecodeError):
        decoded = None
    if decoded is not None:
        documents.append(decoded)
    if page.content_type != "application/ld+json":
        parser = _JsonLdParser()
        parser.feed(page.body.decode("utf-8", errors="replace"))
        for document in parser.documents:
            try:
                documents.append(json.loads(document))
            except json.JSONDecodeError:
                continue
    recipe = next(
        (candidate for document in documents if (candidate := _find_recipe(document)) is not None),
        None,
    )
    if recipe is None:
        return RecipeFacts(None, None, [], [], None, None, [], None)
    ingredients = [Ingredient(name=item) for item in _strings(recipe.get("recipeIngredient"))]
    instructions = _strings(recipe.get("recipeInstructions"))
    categories = _strings(recipe.get("recipeCategory")) + _strings(recipe.get("recipeCuisine"))
    categories += _strings(recipe.get("keywords"))
    author = _attribution(recipe.get("author"))
    title = next(iter(_strings(recipe.get("name"))), None)
    description = next(iter(_strings(recipe.get("description"))), None)
    return RecipeFacts(
        title=title,
        description=description,
        ingredients=ingredients,
        instructions=instructions,
        preparation_minutes=_duration_minutes(recipe.get("prepTime")),
        cooking_minutes=_duration_minutes(recipe.get("cookTime")),
        categories=list(dict.fromkeys(categories))[:30],
        attribution=author,
    )
