@file:UseSerializers(InstantSerializer::class, UuidSerializer::class)
@file:OptIn(ExperimentalSerializationApi::class)

package ru.miveralta.assistant.api.model

import java.time.Instant
import java.time.OffsetDateTime
import java.time.format.DateTimeFormatter
import java.util.UUID
import kotlinx.serialization.ExperimentalSerializationApi
import kotlinx.serialization.KSerializer
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.UseSerializers
import kotlinx.serialization.descriptors.PrimitiveKind
import kotlinx.serialization.descriptors.PrimitiveSerialDescriptor
import kotlinx.serialization.encoding.Decoder
import kotlinx.serialization.encoding.Encoder
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonNamingStrategy

/** Wire format of the v1 contract (contracts/openapi.json). */
object ApiJson {
    /** For the network: tolerates additive fields from newer backends. */
    val lenient: Json = Json {
        namingStrategy = JsonNamingStrategy.SnakeCase
        classDiscriminator = "type"
        ignoreUnknownKeys = true
        explicitNulls = false
        coerceInputValues = true
    }

    /** For contract tests: any field the app does not model is an error. */
    val strict: Json = Json {
        namingStrategy = JsonNamingStrategy.SnakeCase
        classDiscriminator = "type"
    }
}

object InstantSerializer : KSerializer<Instant> {
    override val descriptor = PrimitiveSerialDescriptor("Instant", PrimitiveKind.STRING)
    override fun serialize(encoder: Encoder, value: Instant) =
        encoder.encodeString(DateTimeFormatter.ISO_INSTANT.format(value))
    override fun deserialize(decoder: Decoder): Instant =
        OffsetDateTime.parse(decoder.decodeString()).toInstant()
}

object OffsetDateTimeSerializer : KSerializer<OffsetDateTime> {
    override val descriptor = PrimitiveSerialDescriptor("OffsetDateTime", PrimitiveKind.STRING)
    override fun serialize(encoder: Encoder, value: OffsetDateTime) =
        encoder.encodeString(DateTimeFormatter.ISO_OFFSET_DATE_TIME.format(value))
    override fun deserialize(decoder: Decoder): OffsetDateTime =
        OffsetDateTime.parse(decoder.decodeString())
}

object UuidSerializer : KSerializer<UUID> {
    override val descriptor = PrimitiveSerialDescriptor("UUID", PrimitiveKind.STRING)
    override fun serialize(encoder: Encoder, value: UUID) = encoder.encodeString(value.toString())
    override fun deserialize(decoder: Decoder): UUID = UUID.fromString(decoder.decodeString())
}

@Serializable
data class ErrorDetail(val loc: List<kotlinx.serialization.json.JsonPrimitive>, val msg: String)

@Serializable
data class ErrorBody(
    /** Stable [ErrorCodes] value; localize by code, never show [message] verbatim. */
    val code: String,
    val message: String,
    val requestId: String?,
    val details: List<ErrorDetail>? = null,
)

@Serializable
data class ErrorEnvelope(val error: ErrorBody)

object ErrorCodes {
    const val UNAUTHORIZED = "unauthorized"
    const val SESSION_REVOKED = "session_revoked"
    const val IDEMPOTENCY_KEY_REUSED = "idempotency_key_reused"
    const val INTERACTION_EXPIRED = "interaction_expired"
    const val INTERACTION_STALE = "interaction_stale"
    const val INTERACTION_ALREADY_RESOLVED = "interaction_already_resolved"
    const val PAYLOAD_TOO_LARGE = "payload_too_large"
    const val RATE_LIMITED = "rate_limited"
    const val UNAVAILABLE = "unavailable"
}

@Serializable
data class Page<T>(val items: List<T>, val nextCursor: String?)

@Serializable
enum class Visibility {
    @SerialName("family") FAMILY,
    @SerialName("private") PRIVATE,
}

@Serializable
enum class RecordType {
    @SerialName("idea") IDEA,
    @SerialName("task") TASK,
    @SerialName("shopping_item") SHOPPING_ITEM,
    @SerialName("trip") TRIP,
    @SerialName("recipe") RECIPE,
    @SerialName("movie") MOVIE,
    @SerialName("calendar_event") CALENDAR_EVENT,
    @SerialName("reminder") REMINDER,
    @SerialName("capture") CAPTURE,
}

@Serializable
data class RecordRef(
    val type: RecordType,
    val id: UUID,
    val title: String,
    val url: String? = null,
)
