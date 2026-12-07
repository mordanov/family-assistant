package ru.miveralta.assistant

import java.time.Instant
import java.util.UUID
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test
import ru.miveralta.assistant.api.ApiException
import ru.miveralta.assistant.api.AuthApi
import ru.miveralta.assistant.api.model.Idea
import ru.miveralta.assistant.api.model.IdeaCreate
import ru.miveralta.assistant.api.model.FamilyMember
import ru.miveralta.assistant.api.model.Page
import ru.miveralta.assistant.api.model.PreparationItem
import ru.miveralta.assistant.api.model.ShoppingItem
import ru.miveralta.assistant.api.model.ShoppingList
import ru.miveralta.assistant.api.model.ShoppingStatus
import ru.miveralta.assistant.api.model.Task
import ru.miveralta.assistant.api.model.TaskPriority
import ru.miveralta.assistant.api.model.TaskStatus
import ru.miveralta.assistant.api.model.Trip
import ru.miveralta.assistant.api.model.Visibility
import ru.miveralta.assistant.session.InMemorySessionStore
import ru.miveralta.assistant.session.SessionManager
import ru.miveralta.assistant.session.StoredCredentials
import ru.miveralta.assistant.testing.FakeAuthApi
import ru.miveralta.assistant.testing.T0
import ru.miveralta.assistant.testing.session

@OptIn(ExperimentalCoroutinesApi::class)
class FamilyDomainStateTest {
    @Test
    fun ownerChangeClearsAllDomainDataAndCancelsInflightLoads() = runTest {
        val api = DomainApi()
        val owner = session().me.device.id
        val sessions = sessions(api)
        val domains = FamilyDomainState(this, api, sessions)
        api.ideaPage = { Page(listOf(idea(1)), null) }
        api.tripPage = { Page(listOf(trip(2)), null) }
        api.taskPage = { Page(listOf(task(3)), null) }
        api.shopping = { ShoppingList(UUID(0, 4), "Family", emptyList()) }
        api.members = { listOf(FamilyMember(UUID(0, 5), "Mia")) }

        domains.changeOwner(owner)
        domains.refreshIdeas(owner)
        domains.refreshTrips(owner)
        domains.refreshTasks(owner)
        domains.refreshShopping(owner)
        domains.refreshFamilyMembers(owner)
        runCurrent()

        assertEquals(DomainLoadState.LOADED, domains.ideas.value.loadState)
        assertEquals(DomainLoadState.LOADED, domains.trips.value.loadState)
        assertEquals(DomainLoadState.LOADED, domains.tasks.value.loadState)
        assertEquals(DomainLoadState.EMPTY, domains.shopping.value.loadState)
        assertEquals(listOf("Mia"), domains.familyMembers.value.items.map { it.displayName })

        val loadStarted = CompletableDeferred<Unit>()
        var loadCancelled = false
        api.ideaPage = {
            loadStarted.complete(Unit)
            try {
                CompletableDeferred<Page<Idea>>().await()
            } finally {
                loadCancelled = true
            }
        }
        domains.refreshIdeas(owner)
        assertEquals(DomainLoadState.LOADING, domains.ideas.value.loadState)
        runCurrent()
        loadStarted.await()

        val replacementOwner = UUID(0, 99)
        domains.changeOwner(replacementOwner)
        runCurrent()

        assertTrue(loadCancelled)
        assertEquals(replacementOwner, domains.ideas.value.owner)
        assertEquals(replacementOwner, domains.trips.value.owner)
        assertEquals(replacementOwner, domains.tasks.value.owner)
        assertEquals(replacementOwner, domains.shopping.value.owner)
        assertEquals(replacementOwner, domains.familyMembers.value.owner)
        assertTrue(domains.ideas.value.items.isEmpty())
        assertTrue(domains.trips.value.items.isEmpty())
        assertTrue(domains.tasks.value.items.isEmpty())
        assertTrue(domains.shopping.value.list == null)
        assertTrue(domains.familyMembers.value.items.isEmpty())
        assertEquals(DomainLoadState.EMPTY, domains.ideas.value.loadState)
        assertEquals(DomainLoadState.EMPTY, domains.trips.value.loadState)
        assertEquals(DomainLoadState.EMPTY, domains.tasks.value.loadState)
        assertEquals(DomainLoadState.EMPTY, domains.shopping.value.loadState)
        assertEquals(DomainLoadState.EMPTY, domains.familyMembers.value.loadState)
    }

    @Test
    fun loadingMoreShoppingAppendsTheNextCursorPage() = runTest {
        val api = DomainApi()
        val owner = session().me.device.id
        val firstItem = shoppingItem(1)
        val secondItem = shoppingItem(2)
        val calls = mutableListOf<Pair<String?, Int>>()
        api.shoppingPage = { cursor, limit ->
            calls += cursor to limit
            if (cursor == null) {
                ShoppingList(UUID(0, 4), "Family", listOf(firstItem), nextCursor = "next")
            } else {
                ShoppingList(UUID(0, 4), "Family", listOf(secondItem))
            }
        }
        val domains = FamilyDomainState(this, api, sessions(api))
        domains.changeOwner(owner)

        domains.refreshShopping(owner)
        runCurrent()
        domains.loadMoreShopping(owner)
        runCurrent()

        assertEquals(listOf(firstItem.id, secondItem.id), domains.shopping.value.list?.items?.map { it.id })
        assertEquals(null, domains.shopping.value.list?.nextCursor)
        assertEquals(listOf(null to 50, "next" to 50), calls)
    }

    @Test
    fun ideaAndTripSearchQueriesReachTheAuthenticatedApi() = runTest {
        val api = DomainApi()
        val owner = session().me.device.id
        api.ideaPage = { Page(listOf(idea(31)), "ideas-next") }
        api.tripPage = { Page(listOf(trip(32)), "trips-next") }
        val domains = FamilyDomainState(this, api, sessions(api))
        domains.changeOwner(owner)

        domains.refreshIdeas(owner, query = "fennel")
        domains.refreshTrips(owner, query = "Russia")
        runCurrent()

        assertEquals(listOf("fennel"), api.ideaQueries)
        assertEquals(listOf("Russia"), api.tripQueries)
        assertEquals("ideas-next", domains.ideas.value.nextCursor)
        assertEquals("trips-next", domains.trips.value.nextCursor)
    }

    @Test
    fun loadMoreIdeasTripsAndTasksAppendEachCursorPage() = runTest {
        val api = DomainApi()
        val owner = session().me.device.id
        val calls = mutableListOf<Pair<String, String?>>()
        api.ideaPage = { cursor ->
            calls += "ideas" to cursor
            if (cursor == null) Page(listOf(idea(41)), "ideas-next")
            else Page(listOf(idea(42)), null)
        }
        api.tripPage = { cursor ->
            calls += "trips" to cursor
            if (cursor == null) Page(listOf(trip(43)), "trips-next")
            else Page(listOf(trip(44)), null)
        }
        api.taskPage = { cursor ->
            calls += "tasks" to cursor
            if (cursor == null) Page(listOf(task(45)), "tasks-next")
            else Page(listOf(task(46)), null)
        }
        val domains = FamilyDomainState(this, api, sessions(api))
        domains.changeOwner(owner)

        domains.refreshIdeas(owner, query = "fennel")
        domains.refreshTrips(owner, query = "Russia")
        domains.refreshTasks(owner)
        runCurrent()
        domains.loadMoreIdeas(owner)
        domains.loadMoreTrips(owner)
        domains.loadMoreTasks(owner)
        runCurrent()

        assertEquals(listOf(41L, 42L), domains.ideas.value.items.map { it.id.leastSignificantBits })
        assertEquals(listOf(43L, 44L), domains.trips.value.items.map { it.id.leastSignificantBits })
        assertEquals(listOf(45L, 46L), domains.tasks.value.items.map { it.id.leastSignificantBits })
        assertEquals(null, domains.ideas.value.nextCursor)
        assertEquals(null, domains.trips.value.nextCursor)
        assertEquals(null, domains.tasks.value.nextCursor)
        assertEquals(
            listOf(
                "ideas" to null,
                "trips" to null,
                "tasks" to null,
                "ideas" to "ideas-next",
                "trips" to "trips-next",
                "tasks" to "tasks-next",
            ),
            calls,
        )
    }

    @Test
    fun createRefreshesAuthoritativeIdeasOnSuccessAndRecoverableFailure() = runTest {
        val api = DomainApi()
        val owner = session().me.device.id
        val domains = FamilyDomainState(this, api, sessions(api))
        var authoritative = listOf(idea(10))
        api.ideaPage = { Page(authoritative, null) }
        api.createIdea = { _, _ ->
            authoritative = listOf(idea(10), idea(11))
            idea(11)
        }

        domains.changeOwner(owner)
        domains.refreshIdeas(owner)
        runCurrent()
        domains.createIdea(owner, UUID(0, 12), IdeaCreate(title = "New idea"))
        runCurrent()

        assertTrue(api.tokens.isNotEmpty())
        assertTrue(api.tokens.all { it == "access-1" })
        assertEquals(listOf(10L, 11L), domains.ideas.value.items.map { it.id.leastSignificantBits })
        assertEquals(DomainLoadState.LOADED, domains.ideas.value.loadState)
        assertEquals(null, domains.ideas.value.error)

        authoritative = listOf(idea(13))
        api.createIdea = { _, _ -> throw ApiException(503, "unavailable") }
        val error = runCatching {
            domains.createIdea(owner, UUID(0, 14), IdeaCreate(title = "Retry idea"))
        }.exceptionOrNull()
        runCurrent()

        assertTrue(error is ApiException)
        assertEquals(listOf(13L), domains.ideas.value.items.map { it.id.leastSignificantBits })
        assertEquals(DomainLoadState.LOADED, domains.ideas.value.loadState)
        assertNotNull(domains.ideas.value.error)
        assertFalse(domains.ideas.value.error.isNullOrBlank())
    }

    @Test
    fun failedListRefreshExposesUnavailableState() = runTest {
        val api = DomainApi().apply {
            ideaPage = { throw ApiException(503, "unavailable") }
        }
        val owner = session().me.device.id
        val domains = FamilyDomainState(this, api, sessions(api))

        domains.changeOwner(owner)
        domains.refreshIdeas(owner)
        runCurrent()

        assertEquals(DomainLoadState.UNAVAILABLE, domains.ideas.value.loadState)
        assertTrue(domains.ideas.value.items.isEmpty())
        assertNotNull(domains.ideas.value.error)
    }

    @Test
    fun cancelledMutationDoesNotRefreshOrReplaceTheErrorState() = runTest {
        val api = DomainApi()
        val owner = session().me.device.id
        val domains = FamilyDomainState(this, api, sessions(api))
        var listCalls = 0
        api.ideaPage = {
            listCalls++
            Page(listOf(idea(20)), null)
        }
        domains.changeOwner(owner)
        domains.refreshIdeas(owner)
        runCurrent()
        val callsBeforeMutation = listCalls
        api.createIdea = { _, _ -> throw CancellationException("cancelled") }

        val error = runCatching {
            domains.createIdea(owner, UUID(0, 21), IdeaCreate(title = "Cancelled"))
        }.exceptionOrNull()
        runCurrent()

        assertTrue(error is CancellationException)
        assertEquals(callsBeforeMutation, listCalls)
        assertEquals(DomainLoadState.LOADED, domains.ideas.value.loadState)
        assertEquals(null, domains.ideas.value.error)
    }

    private fun sessions(api: AuthApi) = SessionManager(
        api,
        InMemorySessionStore(StoredCredentials(session = session())),
        now = { T0 },
    )

    private fun idea(id: Long) = Idea(
        id = UUID(0, id),
        title = "Idea $id",
        visibility = Visibility.FAMILY,
        tags = emptyList(),
        sourceCaptures = emptyList(),
        trips = emptyList(),
        tasks = emptyList(),
        createdAt = Instant.parse("2026-12-07T10:00:00Z"),
        updatedAt = Instant.parse("2026-12-07T10:00:00Z"),
    )

    private fun trip(id: Long) = Trip(
        id = UUID(0, id),
        destination = "Destination $id",
        visibility = Visibility.FAMILY,
        participants = emptyList(),
        preparationItems = listOf(
            PreparationItem(
                UUID(1, id),
                "Passport",
                ru.miveralta.assistant.api.model.PreparationStatus.NEEDED,
            ),
        ),
        ideas = emptyList(),
        tasks = emptyList(),
        sourceCaptures = emptyList(),
        createdAt = T0,
        updatedAt = T0,
    )

    private fun task(id: Long) = Task(
        id = UUID(0, id),
        canEdit = true,
        canUpdateStatus = true,
        title = "Task $id",
        priority = TaskPriority.NORMAL,
        visibility = Visibility.PRIVATE,
        status = TaskStatus.OPEN,
        sourceCaptures = emptyList(),
        topics = emptyList(),
        ideas = emptyList(),
        trips = emptyList(),
        createdAt = T0,
        updatedAt = T0,
    )

    private fun shoppingItem(value: Long) = ShoppingItem(
        id = UUID(0, value),
        name = "Item $value",
        quantity = "1",
        status = ShoppingStatus.ACTIVE,
        addedBy = UUID(0, 5),
        createdAt = T0,
        updatedAt = T0,
    )

    private class DomainApi : AuthApi by FakeAuthApi() {
        var ideaPage: suspend (String?) -> Page<Idea> = { Page(emptyList(), null) }
        var tripPage: suspend (String?) -> Page<Trip> = { Page(emptyList(), null) }
        var taskPage: suspend (String?) -> Page<Task> = { Page(emptyList(), null) }
        var shopping: suspend () -> ShoppingList =
            { ShoppingList(UUID(0, 4), "Family", emptyList()) }
        var shoppingPage: suspend (String?, Int) -> ShoppingList = { _, _ -> shopping() }
        var members: suspend () -> List<FamilyMember> = { emptyList() }
        var createIdea: suspend (UUID, IdeaCreate) -> Idea = { _, _ -> error("not configured") }
        val tokens = mutableListOf<String>()
        val ideaQueries = mutableListOf<String?>()
        val tripQueries = mutableListOf<String?>()

        override suspend fun ideas(
            accessToken: String,
            cursor: String?,
            limit: Int,
            query: String?,
        ): Page<Idea> {
            tokens += accessToken
            ideaQueries += query
            return ideaPage(cursor)
        }
        override suspend fun trips(
            accessToken: String,
            cursor: String?,
            limit: Int,
            query: String?,
        ): Page<Trip> {
            tripQueries += query
            return tripPage(cursor)
        }
        override suspend fun tasks(accessToken: String, cursor: String?, limit: Int) = taskPage(cursor)
        override suspend fun shoppingList(
            accessToken: String,
            cursor: String?,
            limit: Int,
        ): ShoppingList = shoppingPage(cursor, limit)
        override suspend fun familyMembers(accessToken: String): List<FamilyMember> {
            tokens += accessToken
            return members()
        }
        override suspend fun createIdea(accessToken: String, key: UUID, body: IdeaCreate): Idea {
            tokens += accessToken
            return createIdea(key, body)
        }

    }
}
