package ru.miveralta.assistant.ui

import java.time.OffsetDateTime
import java.util.UUID
import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Test
import ru.miveralta.assistant.api.model.GoogleCalendarActionOperation
import ru.miveralta.assistant.api.model.GoogleCalendarActionScope
import ru.miveralta.assistant.api.model.GoogleCalendarEvent

class CalendarActionRequestTest {
    @Test
    fun seriesReschedulePreservesSelectedOccurrenceAndEtag() {
        val occurrence = GoogleCalendarEvent(
            eventId = "weekly-occurrence",
            summary = "Piano lesson",
            startAt = OffsetDateTime.parse("2027-01-02T10:00:00+01:00"),
            endAt = OffsetDateTime.parse("2027-01-02T11:00:00+01:00"),
            timezone = "Europe/Madrid",
            etag = "\"occurrence-etag\"",
            recurringEventId = "weekly-series",
        )

        val request = buildCalendarActionRequest(
            calendarId = UUID.fromString("0193a1b2-0000-7000-8000-000000000052"),
            operation = CalendarFormOperation.RESCHEDULE,
            event = occurrence,
            summary = occurrence.summary,
            startAt = "2027-01-02T12:00:00+01:00",
            endAt = "2027-01-02T13:00:00+01:00",
            timezone = "Europe/Madrid",
            scope = GoogleCalendarActionScope.SERIES,
        )

        assertEquals(GoogleCalendarActionOperation.RESCHEDULE, request.operation)
        assertEquals("weekly-occurrence", request.eventId)
        assertEquals("\"occurrence-etag\"", request.expectedEtag)
        assertEquals(GoogleCalendarActionScope.SERIES, request.scope)
        assertEquals(OffsetDateTime.parse("2027-01-02T12:00:00+01:00"), request.startAt)
    }

    @Test
    fun rejectsLocalTimeWithOffsetThatDoesNotMatchItsTimeZone() {
        assertThrows(IllegalArgumentException::class.java) {
            buildCalendarActionRequest(
                calendarId = UUID.fromString("0193a1b2-0000-7000-8000-000000000052"),
                operation = CalendarFormOperation.CREATE,
                event = null,
                summary = "Piano lesson",
                startAt = "2027-01-02T10:00:00+00:00",
                endAt = "2027-01-02T11:00:00+00:00",
                timezone = "Europe/Madrid",
                scope = GoogleCalendarActionScope.OCCURRENCE,
            )
        }
    }
}
