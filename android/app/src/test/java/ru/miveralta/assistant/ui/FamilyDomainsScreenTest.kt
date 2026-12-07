package ru.miveralta.assistant.ui

import java.io.IOException
import java.time.Instant
import java.util.UUID
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.assertCountEquals
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.test.performTextClearance
import androidx.compose.ui.test.performTextInput
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import ru.miveralta.assistant.DomainListUiState
import ru.miveralta.assistant.DomainLoadState
import ru.miveralta.assistant.ShoppingUiState
import ru.miveralta.assistant.api.ApiException
import ru.miveralta.assistant.api.model.Capture
import ru.miveralta.assistant.api.model.CaptureOriginal
import ru.miveralta.assistant.api.model.CaptureSource
import ru.miveralta.assistant.api.model.CaptureStatus
import ru.miveralta.assistant.api.model.FamilyMember
import ru.miveralta.assistant.api.model.Idea
import ru.miveralta.assistant.api.model.IdeaCreate
import ru.miveralta.assistant.api.model.IdeaPatch
import ru.miveralta.assistant.api.model.PreparationItem
import ru.miveralta.assistant.api.model.PreparationStatus
import ru.miveralta.assistant.api.model.RecordRef
import ru.miveralta.assistant.api.model.RecordType
import ru.miveralta.assistant.api.model.ShoppingItem
import ru.miveralta.assistant.api.model.ShoppingItemCreate
import ru.miveralta.assistant.api.model.ShoppingItemPatch
import ru.miveralta.assistant.api.model.ShoppingList
import ru.miveralta.assistant.api.model.ShoppingStatus
import ru.miveralta.assistant.api.model.Task
import ru.miveralta.assistant.api.model.TaskCreate
import ru.miveralta.assistant.api.model.TaskPatch
import ru.miveralta.assistant.api.model.TaskPriority
import ru.miveralta.assistant.api.model.TaskStatus
import ru.miveralta.assistant.api.model.Trip
import ru.miveralta.assistant.api.model.TripCreate
import ru.miveralta.assistant.api.model.TripDateChange
import ru.miveralta.assistant.api.model.TripPatch
import ru.miveralta.assistant.api.model.Visibility
import ru.miveralta.assistant.api.model.UnitConflictChoice

@RunWith(RobolectricTestRunner::class)
class FamilyDomainsScreenTest {
    @get:Rule
    val composeRule = createAndroidComposeRule<ComposeTestActivity>()

    @Test
    fun ideasCanBeCreatedEditedAndArchived() {
        val state = mutableStateOf(DomainListUiState<Idea>())
        val created = mutableStateOf<IdeaCreate?>(null)
        val updated = mutableStateOf<IdeaPatch?>(null)
        val archived = mutableStateOf<UUID?>(null)
        composeRule.setContent {
            MaterialTheme {
                IdeasScreenContent(
                    state.value,
                    onRetry = {},
                    onCreate = { _, request ->
                        created.value = request
                        state.value = state.value.copy(items = listOf(idea()))
                    },
                    onUpdate = { _, patch -> updated.value = patch },
                    onArchive = { archived.value = it.id },
                )
            }
        }

        composeRule.onNodeWithTag("idea-search").assertIsDisplayed()
        composeRule.onNodeWithText("Add idea").performClick()
        composeRule.onNodeWithTag("idea-title").performTextInput("Garden")
        composeRule.onNodeWithText("Save idea").performClick()
        composeRule.runOnIdle {
            assertEquals("Garden", created.value?.title)
            assertEquals(Visibility.FAMILY, created.value?.visibility)
        }
        composeRule.onNodeWithText("Visibility: Family").assertIsDisplayed()
        composeRule.onNodeWithText("Tags: nature").assertIsDisplayed()
        composeRule.onNodeWithText("Linked records: Tallinn trip").assertIsDisplayed()

        composeRule.onNodeWithText("Edit idea").performClick()
        composeRule.onNodeWithTag("idea-title").performTextClearance()
        composeRule.onNodeWithTag("idea-title").performTextInput("Family garden")
        composeRule.onNodeWithText("Save idea").performClick()
        composeRule.runOnIdle { assertEquals("Family garden", updated.value?.title) }

        composeRule.onNodeWithText("Archive idea").performClick()
        composeRule.onNodeWithText("Confirm archive").performClick()
        composeRule.runOnIdle { assertEquals(idea().id, archived.value) }
    }

    @Test
    fun ideasCanCreateAndEditSourceTripAndTaskLinks() {
        val tripRecord = RecordRef(RecordType.TRIP, UUID(0, 20), "Tallinn")
        val taskRecord = RecordRef(RecordType.TASK, UUID(0, 21), "Pack")
        val capture = capture(22, "Travel notes")
        val captureRecord = RecordRef(RecordType.CAPTURE, capture.id, "Travel notes")
        val state = mutableStateOf(DomainListUiState<Idea>())
        val created = mutableStateOf<IdeaCreate?>(null)
        val updated = mutableStateOf<IdeaPatch?>(null)
        composeRule.setContent {
            MaterialTheme {
                IdeasScreenContent(
                    state = state.value,
                    trips = DomainListUiState(
                        items = listOf(trip().copy(id = tripRecord.id, destination = tripRecord.title)),
                    ),
                    tasks = DomainListUiState(
                        items = listOf(taskModel(TaskCreate(title = taskRecord.title)).copy(id = taskRecord.id)),
                    ),
                    sourceCaptures = DomainListUiState(items = listOf(capture)),
                    onRetry = {},
                    onCreate = { _, request ->
                        created.value = request
                        state.value = DomainListUiState(
                            items = listOf(
                                idea().copy(
                                    sourceCaptures = listOf(captureRecord),
                                    trips = listOf(tripRecord),
                                    tasks = listOf(taskRecord),
                                ),
                            ),
                        )
                    },
                    onUpdate = { _, patch -> updated.value = patch },
                    onArchive = {},
                )
            }
        }

        composeRule.onNodeWithText("Add idea").performClick()
        composeRule.onNodeWithTag("idea-title").performTextInput("Weekend plan")
        composeRule.onNodeWithTag("idea-source-capture-${capture.id}").performScrollTo().performClick()
        composeRule.onNodeWithTag("idea-trip-${tripRecord.id}").performScrollTo().performClick()
        composeRule.onNodeWithTag("idea-task-${taskRecord.id}").performScrollTo().performClick()
        composeRule.onNodeWithText("Save idea").performClick()
        composeRule.runOnIdle {
            assertEquals(listOf(capture.id), created.value?.sourceCaptureIds)
            assertEquals(listOf(tripRecord.id), created.value?.tripIds)
            assertEquals(listOf(taskRecord.id), created.value?.taskIds)
        }

        composeRule.onNodeWithText("Edit idea").performClick()
        composeRule.onNodeWithTag("idea-task-${taskRecord.id}").performScrollTo().performClick()
        composeRule.onNodeWithText("Save idea").performClick()
        composeRule.runOnIdle {
            assertEquals(listOf(capture.id), updated.value?.sourceCaptureIds)
            assertEquals(listOf(tripRecord.id), updated.value?.tripIds)
            assertEquals(emptyList<UUID>(), updated.value?.taskIds)
        }
    }

    @Test
    fun retryingTheSameIdeaCreateIntentReusesItsIdempotencyKey() {
        val keys = mutableListOf<UUID>()
        var attempts = 0
        composeRule.setContent {
            MaterialTheme {
                IdeasScreenContent(
                    state = DomainListUiState(),
                    onRetry = {},
                    onCreate = { key, _ ->
                        keys += key
                        if (attempts++ == 0) throw IOException("offline")
                    },
                    onUpdate = { _, _ -> },
                    onArchive = {},
                )
            }
        }

        composeRule.onNodeWithText("Add idea").performClick()
        composeRule.onNodeWithTag("idea-title").performTextInput("Garden")
        composeRule.onNodeWithText("Save idea").performClick()
        composeRule.onNodeWithText("Save idea").performClick()

        composeRule.runOnIdle {
            assertEquals(2, keys.size)
            assertEquals(keys.first(), keys.last())
        }
    }

    @Test
    fun tripsCanBeCreatedWithDatesParticipantsAndPreparationHistory() {
        val state = mutableStateOf(DomainListUiState<Trip>())
        val members = DomainListUiState(items = listOf(FamilyMember(UUID(0, 7), "Boris")))
        val availableIdeas = listOf(
            idea(),
            idea().copy(id = UUID(0, 12), title = "Seeds"),
        )
        val availableTasks = listOf(taskModel(TaskCreate(title = "Pack supplies")))
        val sourceCapture = capture(13, "Booking details")
        val otherCapture = capture(14, "Packing list")
        val created = mutableStateOf<TripCreate?>(null)
        val changedPacked = mutableStateOf<PreparationStatus?>(null)
        val updated = mutableStateOf<TripPatch?>(null)
        val archived = mutableStateOf<UUID?>(null)
        val historyLoaded = mutableStateOf(false)
        val history = listOf(
            TripDateChange(
                UUID(0, 8),
                oldStartDate = "2026-07-01",
                newStartDate = "2026-07-02",
                changedBy = UUID(0, 7),
                changedAt = Instant.parse("2026-01-01T10:00:00Z"),
            ),
        )
        composeRule.setContent {
            MaterialTheme {
                TripsScreenContent(
                    state = state.value,
                    members = members,
                    ideas = DomainListUiState(items = availableIdeas),
                    tasks = DomainListUiState(items = availableTasks),
                    sourceCaptures = DomainListUiState(items = listOf(sourceCapture, otherCapture)),
                    dateHistory = history,
                    onRetry = {},
                    onCreate = { _, request -> created.value = request },
                    onUpdate = { _, patch -> updated.value = patch },
                    onArchive = { archived.value = it.id },
                    onPreparationStatus = { _, item, status ->
                        changedPacked.value = status
                        state.value = state.value.copy(
                            items = state.value.items.map {
                                it.copy(preparationItems = listOf(item.copy(status = status)))
                            },
                        )
                    },
                    onLoadHistory = { historyLoaded.value = true },
                )
            }
        }

        composeRule.onNodeWithTag("trip-search").assertIsDisplayed()
        composeRule.onNodeWithText("Add trip").performClick()
        composeRule.onNodeWithTag("trip-destination").performTextInput("Tallinn")
        composeRule.onNodeWithTag("trip-start-date").performTextInput("2026-07-01")
        composeRule.onNodeWithTag("trip-end-date").performTextInput("2026-07-05")
        composeRule.onNodeWithTag("trip-preparation").performTextInput("Passport")
        composeRule.onNodeWithTag("trip-participant-${UUID(0, 7)}").performScrollTo().performClick()
        composeRule.onNodeWithTag("trip-source-capture-${sourceCapture.id}").performScrollTo().performClick()
        composeRule.onNodeWithText("Save trip").performClick()
        composeRule.runOnIdle {
            assertEquals("Tallinn", created.value?.destination)
            assertEquals("2026-07-01", created.value?.startDate)
            assertEquals(listOf(UUID(0, 7)), created.value?.participantIds)
            assertEquals(listOf("Passport"), created.value?.preparationItems?.map { it.name })
            assertEquals(listOf(sourceCapture.id), created.value?.sourceCaptureIds)
        }

        val trip = trip().copy(
            ideas = listOf(RecordRef(RecordType.IDEA, UUID(0, 1), "Garden")),
            sourceCaptures = listOf(RecordRef(RecordType.CAPTURE, sourceCapture.id, "Booking details")),
        )
        state.value = DomainListUiState(items = listOf(trip), loadState = DomainLoadState.LOADED)
        composeRule.onNodeWithText("Linked records: Garden, Booking details").assertIsDisplayed()
        composeRule.onNodeWithText("Mark packed").performScrollTo().performClick()
        composeRule.runOnIdle { assertEquals(PreparationStatus.PACKED, changedPacked.value) }
        composeRule.onAllNodesWithText("Date history for Tallinn").assertCountEquals(0)
        composeRule.onNodeWithText("Date history").performScrollTo().performClick()
        composeRule.runOnIdle { assertTrue(historyLoaded.value) }
        composeRule.onNodeWithText("Date history for Tallinn").assertIsDisplayed()
        composeRule.onAllNodesWithText("2026-07-01", substring = true).assertCountEquals(2)
        composeRule.onNodeWithText("Close").performClick()

        composeRule.onNodeWithText("Edit trip").performScrollTo().performClick()
        composeRule.onNodeWithTag("trip-idea-${UUID(0, 12)}").performScrollTo().performClick()
        composeRule.onNodeWithTag("trip-task-${availableTasks.single().id}").performScrollTo().performClick()
        composeRule.onNodeWithTag("trip-source-capture-${otherCapture.id}").performScrollTo().performClick()
        composeRule.onNodeWithTag("trip-start-date").performTextClearance()
        composeRule.onNodeWithTag("trip-start-date").performTextInput("2026-07-02")
        composeRule.onNodeWithTag("trip-preparation").performTextClearance()
        composeRule.onNodeWithTag("trip-preparation").performTextInput("Passport, Charger")
        composeRule.onNodeWithText("Save trip").performClick()
        composeRule.runOnIdle {
            assertEquals("2026-07-02", updated.value?.startDate)
            assertEquals(
                listOf("Passport", "Charger"),
                updated.value?.preparationItems?.map { it.name },
            )
            assertEquals(setOf(UUID(0, 1), UUID(0, 12)), updated.value?.ideaIds?.toSet())
            assertEquals(setOf(availableTasks.single().id), updated.value?.taskIds?.toSet())
            assertEquals(setOf(sourceCapture.id, otherCapture.id), updated.value?.sourceCaptureIds?.toSet())
        }

        composeRule.onNodeWithText("Archive trip").performScrollTo().performClick()
        composeRule.onNodeWithText("Confirm archive").performClick()
        composeRule.runOnIdle { assertEquals(trip.id, archived.value) }
    }

    @Test
    fun tasksCanCreateAndEditDueTimeSourceCaptureAndTopics() {
        val sourceCapture = capture(31, "Repair instructions")
        val state = mutableStateOf(DomainListUiState<Task>())
        val created = mutableStateOf<TaskCreate?>(null)
        val updated = mutableStateOf<TaskPatch?>(null)
        composeRule.setContent {
            MaterialTheme {
                TasksScreenContent(
                    state = state.value,
                    members = DomainListUiState(),
                    currentUserId = UUID(0, 6),
                    sourceCaptures = DomainListUiState(items = listOf(sourceCapture)),
                    onRetry = {},
                    onCreate = { _, request ->
                        created.value = request
                        state.value = DomainListUiState(
                            items = listOf(
                                taskModel(request).copy(
                                    dueAt = request.dueAt,
                                    dueTimezone = request.dueTimezone,
                                    sourceCaptures = listOf(
                                        RecordRef(RecordType.CAPTURE, sourceCapture.id, "Repair instructions"),
                                    ),
                                    topics = request.topics,
                                ),
                            ),
                        )
                    },
                    onUpdate = { _, patch -> updated.value = patch },
                    onCancel = {},
                )
            }
        }

        composeRule.onNodeWithText("Add task").performClick()
        composeRule.onNodeWithTag("task-title").performTextInput("Repair tap")
        composeRule.onNodeWithTag("task-due-date").performTextInput("2026-07-01")
        composeRule.onNodeWithTag("task-due-time").performTextInput("10:30")
        composeRule.onNodeWithTag("task-due-timezone").performTextClearance()
        composeRule.onNodeWithTag("task-due-timezone").performTextInput("Not/AZone")
        composeRule.onNodeWithText("Save task").assertIsNotEnabled()
        composeRule.onNodeWithTag("task-due-timezone").performTextClearance()
        composeRule.onNodeWithTag("task-due-timezone").performTextInput("Asia/Tokyo")
        composeRule.onNodeWithTag("task-topics").performTextInput("plumbing, urgent")
        composeRule.onNodeWithTag("task-source-capture-${sourceCapture.id}").performScrollTo().performClick()
        composeRule.onNodeWithText("Save task").performClick()
        composeRule.runOnIdle {
            assertEquals(Instant.parse("2026-07-01T01:30:00Z"), created.value?.dueAt)
            assertEquals("Asia/Tokyo", created.value?.dueTimezone)
            assertEquals(listOf(sourceCapture.id), created.value?.sourceCaptureIds)
            assertEquals(listOf("plumbing", "urgent"), created.value?.topics)
        }
        composeRule.onNodeWithText("Topics: plumbing, urgent").assertIsDisplayed()
        composeRule.onNodeWithText("Source captures: Repair instructions").assertIsDisplayed()

        composeRule.onNodeWithText("Edit task").performScrollTo().performClick()
        composeRule.onNodeWithTag("task-due-time").performTextClearance()
        composeRule.onNodeWithTag("task-due-time").performTextInput("11:15")
        composeRule.onNodeWithText("Save task").performClick()
        composeRule.runOnIdle {
            assertEquals(Instant.parse("2026-07-01T02:15:00Z"), updated.value?.dueAt)
            assertEquals("Asia/Tokyo", updated.value?.dueTimezone)
            assertEquals(listOf(sourceCapture.id), updated.value?.sourceCaptureIds)
            assertEquals(listOf("plumbing", "urgent"), updated.value?.topics)
        }
    }

    @Test
    fun taskDueTimeRejectsNonexistentAndAmbiguousLocalTimes() {
        composeRule.setContent {
            MaterialTheme {
                TasksScreenContent(
                    state = DomainListUiState(),
                    members = DomainListUiState(),
                    currentUserId = UUID(0, 6),
                    onRetry = {},
                    onCreate = { _, _ -> },
                    onUpdate = { _, _ -> },
                    onCancel = {},
                )
            }
        }

        composeRule.onNodeWithText("Add task").performClick()
        composeRule.onNodeWithTag("task-title").performTextInput("Call the school")
        composeRule.onNodeWithTag("task-due-date").performTextInput("2026-03-29")
        composeRule.onNodeWithTag("task-due-time").performTextInput("02:30")
        composeRule.onNodeWithTag("task-due-timezone").performTextClearance()
        composeRule.onNodeWithTag("task-due-timezone").performTextInput("Europe/Madrid")
        composeRule.onNodeWithText("Save task").assertIsNotEnabled()

        composeRule.onNodeWithTag("task-due-date").performTextClearance()
        composeRule.onNodeWithTag("task-due-date").performTextInput("2026-10-25")
        composeRule.onNodeWithText("Save task").assertIsNotEnabled()
    }

    @Test
    fun assigningATaskToAnotherMemberRequiresExactConfirmation() {
        val created = mutableStateOf<TaskCreate?>(null)
        val state = mutableStateOf(DomainListUiState<Task>())
        val updated = mutableStateOf<TaskPatch?>(null)
        val cancelled = mutableStateOf<UUID?>(null)
        composeRule.setContent {
            MaterialTheme {
                TasksScreenContent(
                    state = state.value,
                    members = DomainListUiState(items = listOf(FamilyMember(UUID(0, 7), "Boris"))),
                    currentUserId = UUID(0, 6),
                    onRetry = {},
                    onCreate = { _, request ->
                        created.value = request
                        state.value = DomainListUiState(items = listOf(taskModel(request)))
                    },
                    onUpdate = { task, patch ->
                        updated.value = patch
                        state.value = state.value.copy(
                            items = listOf(
                                task.copy(
                                    title = patch.title ?: task.title,
                                    dueDate = patch.dueDate ?: task.dueDate,
                                    priority = patch.priority ?: task.priority,
                                    status = patch.status ?: task.status,
                                ),
                            ),
                        )
                    },
                    onCancel = { cancelled.value = it.id },
                )
            }
        }

        composeRule.onNodeWithText("Add task").performClick()
        composeRule.onNodeWithTag("task-title").performTextInput("Mow lawn")
        composeRule.onNodeWithTag("task-due-date").performTextInput("2026-07-01")
        composeRule.onNodeWithTag("task-assignee-${UUID(0, 7)}").performScrollTo().performClick()
        composeRule.onNodeWithText("Save task").performClick()
        composeRule.onNodeWithText("Assign “Mow lawn” to Boris?").assertIsDisplayed()
        composeRule.runOnIdle { assertNull(created.value) }
        composeRule.onNodeWithText("Assign task").performClick()
        composeRule.runOnIdle {
            assertEquals("Mow lawn", created.value?.title)
            assertEquals(UUID(0, 7), created.value?.assigneeId)
            assertEquals(
                "Mow lawn" to UUID(0, 7),
                created.value?.assignmentConfirmation?.let { it.taskTitle to it.assigneeId },
            )
            assertEquals(Visibility.PRIVATE, created.value?.visibility)
            assertEquals("2026-07-01", created.value?.dueDate)
            assertNull(created.value?.dueAt)
            assertNull(created.value?.dueTimezone)
        }

        composeRule.onNodeWithText("Edit task").performScrollTo().performClick()
        composeRule.onNodeWithTag("task-title").performTextClearance()
        composeRule.onNodeWithTag("task-title").performTextInput("Mow front lawn")
        composeRule.onNodeWithText("High").performScrollTo().performClick()
        composeRule.onNodeWithText("Save task").performClick()
        composeRule.onNodeWithText("Assign “Mow front lawn” to Boris?").assertIsDisplayed()
        composeRule.onNodeWithText("Assign task").performClick()
        composeRule.runOnIdle {
            assertEquals("Mow front lawn", updated.value?.title)
            assertEquals(TaskPriority.HIGH, updated.value?.priority)
        }

        composeRule.onNodeWithText("Complete").performScrollTo().performClick()
        composeRule.runOnIdle { assertEquals(TaskStatus.COMPLETED, updated.value?.status) }
        composeRule.onNodeWithText("Reopen").performScrollTo().performClick()
        composeRule.runOnIdle { assertEquals(TaskStatus.OPEN, updated.value?.status) }
        composeRule.onNodeWithText("Cancel task").performScrollTo().performClick()
        composeRule.runOnIdle { assertEquals(UUID(0, 11), cancelled.value) }
    }

    @Test
    fun assigneeCanChangeTaskStatusButCannotEditOrCancelIt() {
        val assigneeId = UUID(0, 6)
        val assignedTask = taskModel(TaskCreate(title = "Pack bags")).copy(
            canEdit = false,
            canUpdateStatus = true,
            assigneeId = assigneeId,
        )
        val state = mutableStateOf(DomainListUiState(items = listOf(assignedTask)))
        val updated = mutableStateOf<TaskPatch?>(null)

        composeRule.setContent {
            MaterialTheme {
                TasksScreenContent(
                    state = state.value,
                    members = DomainListUiState(),
                    currentUserId = assigneeId,
                    onRetry = {},
                    onCreate = { _, _ -> },
                    onUpdate = { _, patch -> updated.value = patch },
                    onCancel = {},
                )
            }
        }

        composeRule.onAllNodesWithText("Edit task").assertCountEquals(0)
        composeRule.onAllNodesWithText("Cancel task").assertCountEquals(0)
        composeRule.onNodeWithText("Complete").performScrollTo().performClick()
        composeRule.runOnIdle { assertEquals(TaskStatus.COMPLETED, updated.value?.status) }

        state.value = DomainListUiState(
            items = listOf(
                assignedTask.copy(
                    id = UUID(0, 12),
                    visibility = Visibility.FAMILY,
                    assigneeId = null,
                    canUpdateStatus = false,
                ),
            ),
        )
        composeRule.onAllNodesWithText("Edit task").assertCountEquals(0)
        composeRule.onAllNodesWithText("Complete").assertCountEquals(0)
        composeRule.onAllNodesWithText("Cancel task").assertCountEquals(0)
    }

    @Test
    fun shoppingSupportsPurchaseUndoAndRequiresConfirmationBeforeRemoval() {
        val item = shoppingItem()
        val state = mutableStateOf(
            ShoppingUiState(
                list = ShoppingList(UUID(0, 9), "Family", listOf(item)),
                loadState = DomainLoadState.LOADED,
            ),
        )
        val removed = mutableStateOf<UUID?>(null)
        val updated = mutableStateOf<ru.miveralta.assistant.api.model.ShoppingItemPatch?>(null)
        var purchased = false
        composeRule.setContent {
            MaterialTheme {
                ShoppingScreenContent(
                    state = state.value,
                    onRetry = {},
                    onAdd = { _, _ -> },
                    onUpdate = { existing, patch ->
                        updated.value = patch
                        state.value = state.value.copy(
                            list = state.value.list?.copy(
                                items = state.value.list!!.items.map {
                                    if (it.id == existing.id) {
                                        it.copy(
                                            name = patch.name ?: it.name,
                                            quantity = patch.quantity ?: it.quantity,
                                            unit = patch.unit ?: it.unit,
                                            category = patch.category ?: it.category,
                                        )
                                    } else {
                                        it
                                    }
                                },
                            ),
                        )
                    },
                    onPurchase = { purchased = true },
                    onUndo = { purchased = false },
                    onRemove = { removed.value = it.id },
                )
            }
        }

        composeRule.onNodeWithText("Edit item").performClick()
        composeRule.onNodeWithTag("shopping-quantity").performTextClearance()
        composeRule.onNodeWithTag("shopping-quantity").performTextInput("2")
        composeRule.onNodeWithTag("shopping-unit").performTextInput("L")
        composeRule.onNodeWithTag("shopping-category").performTextInput("Dairy")
        composeRule.onNodeWithText("Save item").performClick()
        composeRule.runOnIdle {
            assertEquals("2", updated.value?.quantity)
            assertEquals("L", updated.value?.unit)
            assertEquals("Dairy", updated.value?.category)
        }

        composeRule.onNodeWithText("Mark purchased").performClick()
        composeRule.runOnIdle { assertTrue(purchased) }
        state.value = state.value.copy(
            list = state.value.list?.copy(
                items = state.value.list!!.items.map { it.copy(status = ShoppingStatus.PURCHASED) },
            ),
        )
        composeRule.onNodeWithText("Undo purchase").performClick()
        composeRule.runOnIdle { assertTrue(!purchased) }
        state.value = state.value.copy(
            list = state.value.list?.copy(
                items = state.value.list!!.items.map { it.copy(status = ShoppingStatus.ACTIVE) },
            ),
        )

        composeRule.onNodeWithText("Remove").performClick()
        composeRule.onNodeWithText("Remove “Milk” from shopping list?").assertIsDisplayed()
        composeRule.runOnIdle { assertNull(removed.value) }
        composeRule.onNodeWithText("Confirm removal").performClick()
        composeRule.runOnIdle { assertEquals(item.id, removed.value) }
    }

    @Test
    fun editingAnItemWithOptionalFieldsUnsetDoesNotSendEmptyValues() {
        val patch = mutableStateOf<ShoppingItemPatch?>(null)
        composeRule.setContent {
            MaterialTheme {
                ShoppingScreenContent(
                    state = ShoppingUiState(
                        list = ShoppingList(UUID(0, 9), "Family", listOf(shoppingItem())),
                        loadState = DomainLoadState.LOADED,
                    ),
                    onRetry = {},
                    onAdd = { _, _ -> },
                    onUpdate = { _, value -> patch.value = value },
                    onPurchase = {},
                    onUndo = {},
                    onRemove = {},
                )
            }
        }

        composeRule.onNodeWithText("Edit item").performClick()
        composeRule.onNodeWithTag("shopping-quantity").performTextClearance()
        composeRule.onNodeWithTag("shopping-quantity").performTextInput("2")
        composeRule.onNodeWithText("Save item").performClick()

        composeRule.runOnIdle {
            assertEquals("2", patch.value?.quantity)
            assertNull(patch.value?.unit)
            assertNull(patch.value?.category)
        }
    }

    @Test
    fun purchasedItemsCannotBeEditedButCanBeRestored() {
        composeRule.setContent {
            MaterialTheme {
                ShoppingScreenContent(
                    state = ShoppingUiState(
                        list = ShoppingList(
                            UUID(0, 9),
                            "Family",
                            listOf(shoppingItem().copy(status = ShoppingStatus.PURCHASED)),
                        ),
                        loadState = DomainLoadState.LOADED,
                    ),
                    onRetry = {},
                    onAdd = { _, _ -> },
                    onUpdate = { _, _ -> },
                    onPurchase = {},
                    onUndo = {},
                    onRemove = {},
                )
            }
        }

        composeRule.onAllNodesWithText("Edit item").assertCountEquals(0)
        composeRule.onNodeWithText("Undo purchase").assertIsDisplayed()
    }

    @Test
    fun shoppingLoadsAnotherPageOnlyWhenTheServerReturnsACursor() {
        var loads = 0
        composeRule.setContent {
            MaterialTheme {
                ShoppingScreenContent(
                    state = ShoppingUiState(
                        list = ShoppingList(
                            UUID(0, 9),
                            "Family",
                            listOf(shoppingItem()),
                            nextCursor = "opaque-cursor",
                        ),
                        loadState = DomainLoadState.LOADED,
                    ),
                    onRetry = {},
                    onLoadMore = { loads++ },
                    onAdd = { _, _ -> },
                    onUpdate = { _, _ -> },
                    onPurchase = {},
                    onUndo = {},
                    onRemove = {},
                )
            }
        }

        composeRule.onNodeWithText("Load more items").performClick()

        assertEquals(1, loads)
    }

    @Test
    fun incompatibleShoppingUnitRequiresAnExplicitMatchingResolution() {
        val existing = shoppingItem().copy(unit = "L")
        val state = ShoppingUiState(
            list = ShoppingList(UUID(0, 9), "Family", listOf(existing)),
            loadState = DomainLoadState.LOADED,
        )
        val keys = mutableListOf<UUID>()
        var attempts = 0
        var resolved: ShoppingItemCreate? = null
        composeRule.setContent {
            MaterialTheme {
                ShoppingScreenContent(
                    state = state,
                    onRetry = {},
                    onAdd = { key, body ->
                        keys += key
                        if (attempts++ == 0) throw ApiException(409, "SHOPPING_UNIT_CONFLICT")
                        resolved = body
                    },
                    onUpdate = { _, _ -> },
                    onPurchase = {},
                    onUndo = {},
                    onRemove = {},
                )
            }
        }

        composeRule.onNodeWithText("Add item").performClick()
        composeRule.onNodeWithTag("shopping-name").performTextInput("Milk")
        composeRule.onNodeWithTag("shopping-quantity").performTextClearance()
        composeRule.onNodeWithTag("shopping-quantity").performTextInput("2")
        composeRule.onNodeWithTag("shopping-unit").performTextInput("cup")
        composeRule.onNodeWithTag("shopping-category").performTextInput("Dairy")
        composeRule.onNodeWithText("Save item").performClick()
        composeRule.onNodeWithText("An item with an incompatible unit exists. Choose how to add this item.")
            .performScrollTo().assertIsDisplayed()
        composeRule.onNodeWithText("Use L from “Milk”").performScrollTo().performClick()
        composeRule.onNodeWithText("Save item").performClick()

        composeRule.runOnIdle {
            assertEquals(2, keys.size)
            assertTrue(keys.first() != keys.last())
            assertEquals(UnitConflictChoice.USE_EXISTING_UNIT, resolved?.unitConflictChoice)
            assertEquals(existing.id, resolved?.existingItemId)
            assertEquals("2", resolved?.quantity)
            assertEquals("cup", resolved?.unit)
            assertEquals("Dairy", resolved?.category)
        }
    }

    @Test
    fun drawerSelectionStillChoosesEachFamilyDomainDestination() {
        val selected = mutableStateOf(HomeDestination.CHAT)
        composeRule.setContent {
            MaterialTheme {
                HomeDrawer(
                    selected = selected.value,
                    displayName = "Anna",
                    familyName = "Family",
                    onSelect = { selected.value = it },
                    onSignOut = {},
                )
            }
        }

        listOf(
            "Ideas" to HomeDestination.IDEAS,
            "Trips" to HomeDestination.TRIPS,
            "Tasks" to HomeDestination.TASKS,
            "Shopping" to HomeDestination.SHOPPING,
        ).forEach { (label, destination) ->
            composeRule.onNodeWithText(label).performScrollTo().performClick()
            composeRule.runOnIdle { assertEquals(destination, selected.value) }
        }
    }

    @Test
    fun domainLoadPanelLabelsLoadingAndProvidesRetryForUnavailableState() {
        val loadState = mutableStateOf(DomainLoadState.LOADING)
        val retryCount = mutableStateOf(0)
        composeRule.setContent {
            MaterialTheme {
                DomainLoadPanel(
                    loadState = loadState.value,
                    error = if (loadState.value == DomainLoadState.UNAVAILABLE) "offline" else null,
                    emptyMessage = ru.miveralta.assistant.R.string.idea_empty,
                    onRetry = { retryCount.value++ },
                )
            }
        }

        composeRule.onNodeWithContentDescription("Loading list…").assertIsDisplayed()
        loadState.value = DomainLoadState.UNAVAILABLE
        composeRule.onNodeWithText("This list is unavailable. Check your connection and try again.")
            .assertIsDisplayed()
        composeRule.onAllNodesWithText("offline").assertCountEquals(0)
        composeRule.onNodeWithText("Retry").performClick()
        composeRule.runOnIdle { assertEquals(1, retryCount.value) }

        loadState.value = DomainLoadState.EMPTY
        composeRule.onNodeWithText("No ideas yet.").assertIsDisplayed()
    }
}

private fun idea() = Idea(
    id = UUID(0, 1),
    title = "Garden",
    visibility = Visibility.FAMILY,
    tags = listOf("nature"),
    sourceCaptures = emptyList(),
    trips = listOf(RecordRef(RecordType.TRIP, UUID(0, 10), "Tallinn trip")),
    tasks = emptyList(),
    createdAt = Instant.parse("2026-01-01T10:00:00Z"),
    updatedAt = Instant.parse("2026-01-01T10:00:00Z"),
)

private fun trip() = Trip(
    id = UUID(0, 2),
    destination = "Tallinn",
    startDate = "2026-07-01",
    endDate = "2026-07-05",
    visibility = Visibility.FAMILY,
    participants = emptyList(),
    preparationItems = listOf(
        PreparationItem(UUID(0, 3), "Passport", PreparationStatus.NEEDED),
    ),
    ideas = emptyList(),
    tasks = emptyList(),
    sourceCaptures = emptyList(),
    createdAt = Instant.parse("2026-01-01T10:00:00Z"),
    updatedAt = Instant.parse("2026-01-01T10:00:00Z"),
)

private fun shoppingItem() = ShoppingItem(
    id = UUID(0, 4),
    name = "Milk",
    quantity = "1",
    status = ShoppingStatus.ACTIVE,
    addedBy = UUID(0, 5),
    createdAt = Instant.parse("2026-01-01T10:00:00Z"),
    updatedAt = Instant.parse("2026-01-01T10:00:00Z"),
)

private fun taskModel(request: TaskCreate) = Task(
    id = UUID(0, 11),
    canEdit = true,
    canUpdateStatus = true,
    title = request.title,
    description = request.description,
    dueDate = request.dueDate,
    priority = request.priority,
    visibility = request.visibility,
    assigneeId = request.assigneeId,
    status = TaskStatus.OPEN,
    sourceCaptures = emptyList(),
    topics = emptyList(),
    ideas = emptyList(),
    trips = emptyList(),
    createdAt = Instant.parse("2026-01-01T10:00:00Z"),
    updatedAt = Instant.parse("2026-01-01T10:00:00Z"),
)

private fun capture(id: Long, text: String) = Capture(
    id = UUID(0, id),
    conversationId = null,
    source = CaptureSource.CHAT_TEXT,
    original = CaptureOriginal(text = text, url = null, attachments = emptyList()),
    status = CaptureStatus.PROCESSED,
    visibility = Visibility.FAMILY,
    clientCreatedAt = Instant.parse("2026-01-01T10:00:00Z"),
    createdAt = Instant.parse("2026-01-01T10:00:00Z"),
    updatedAt = Instant.parse("2026-01-01T10:00:00Z"),
)
