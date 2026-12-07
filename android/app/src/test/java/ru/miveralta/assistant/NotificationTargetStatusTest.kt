package ru.miveralta.assistant

import java.time.Instant
import java.util.UUID
import org.junit.Assert.assertEquals
import org.junit.Test
import ru.miveralta.assistant.api.model.NotificationHistoryItem

class NotificationTargetStatusTest {
    @Test
    fun exactNotificationTargetDistinguishesLoadingFoundAndNotFound() {
        val targetId = UUID.fromString("0193a1b2-0000-7000-8000-000000000030")
        val item = NotificationHistoryItem(
            id = UUID.fromString("0193a1b2-0000-7000-8000-000000000031"),
            notificationId = targetId,
            reminderId = UUID.fromString("0193a1b2-0000-7000-8000-000000000032"),
            title = "Water plants",
            occurrenceAt = Instant.parse("2026-12-07T10:00:00Z"),
            status = "sent",
            failureCode = null,
            sentAt = Instant.parse("2026-12-07T10:00:01Z"),
        )

        assertEquals(
            NotificationTargetStatus.LOADING,
            notificationTargetStatus(targetId, emptyList(), loading = true),
        )
        assertEquals(
            NotificationTargetStatus.FOUND,
            notificationTargetStatus(targetId, listOf(item), loading = false),
        )
        assertEquals(
            NotificationTargetStatus.NOT_FOUND,
            notificationTargetStatus(targetId, emptyList(), loading = false),
        )
        assertEquals(
            NotificationTargetStatus.NONE,
            notificationTargetStatus(null, listOf(item), loading = false),
        )
    }
}
