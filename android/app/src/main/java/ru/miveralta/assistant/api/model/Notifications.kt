@file:UseSerializers(InstantSerializer::class, UuidSerializer::class)

package ru.miveralta.assistant.api.model

import java.time.Instant
import java.util.UUID
import kotlinx.serialization.Serializable
import kotlinx.serialization.UseSerializers

@Serializable
data class ReminderRecurrence(
    val frequency: String,
    val weekdays: List<Int> = emptyList(),
)

@Serializable
data class Reminder(
    val id: UUID,
    val title: String,
    val dueAt: Instant,
    val timezone: String,
    val recipientType: String,
    val recipientMemberId: UUID?,
    val status: String,
)

@Serializable
data class ReminderCreate(
    val title: String,
    val dueAt: Instant,
    val timezone: String,
    val recipientType: String = "family",
    val recipientMemberId: UUID? = null,
    val recurrence: ReminderRecurrence? = null,
    val sourceCaptureId: UUID? = null,
)

@Serializable
data class ReminderAction(
    val action: String,
    val snoozeUntil: Instant? = null,
)

@Serializable
data class NotificationPreferences(
    val pushEnabled: Boolean,
    val timezone: String,
    val quietStart: String? = null,
    val quietEnd: String? = null,
)

@Serializable
data class PushDeviceRegistration(
    val token: String? = null,
    val permission: String,
)

@Serializable
data class PushDeviceRegistrationView(
    val permission: String,
    val status: String,
)

@Serializable
data class NotificationHistoryItem(
    val id: UUID,
    val notificationId: UUID,
    val reminderId: UUID,
    val title: String,
    val occurrenceAt: Instant,
    val status: String,
    val failureCode: String?,
    val sentAt: Instant?,
)
