package ru.miveralta.assistant.notifications

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class PushRegistrationTest {
    @Test
    fun deniedPermissionErasesTokenAndUnknownPermissionDoesNotClaimDelivery() {
        val denied = pushRegistration(permissionGranted = false, token = "stale-token")
        val unknown = pushRegistration(permissionGranted = true, token = null)

        assertEquals("denied", denied.permission)
        assertNull(denied.token)
        assertEquals("unknown", unknown.permission)
        assertNull(unknown.token)
    }

    @Test
    fun grantedPermissionRegistersOnlyTheAvailableToken() {
        val registration = pushRegistration(permissionGranted = true, token = "fcm-token")

        assertEquals("granted", registration.permission)
        assertEquals("fcm-token", registration.token)
    }
}
