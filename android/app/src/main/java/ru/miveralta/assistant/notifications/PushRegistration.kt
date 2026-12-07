package ru.miveralta.assistant.notifications

import ru.miveralta.assistant.api.model.PushDeviceRegistration

internal fun pushRegistration(permissionGranted: Boolean, token: String?): PushDeviceRegistration =
    when {
        !permissionGranted -> PushDeviceRegistration(permission = "denied")
        token.isNullOrBlank() -> PushDeviceRegistration(permission = "unknown")
        else -> PushDeviceRegistration(token = token, permission = "granted")
    }
