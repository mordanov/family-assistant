package ru.miveralta.assistant.notifications

import ru.miveralta.assistant.api.model.PushDeviceRegistration

internal enum class SessionPushRegistrationAction {
    NONE,
    REGISTER_DENIED,
    FETCH_CURRENT_TOKEN,
}

internal fun sessionPushRegistrationAction(
    sessionAvailable: Boolean,
    permissionGranted: Boolean,
): SessionPushRegistrationAction = when {
    !sessionAvailable -> SessionPushRegistrationAction.NONE
    permissionGranted -> SessionPushRegistrationAction.FETCH_CURRENT_TOKEN
    else -> SessionPushRegistrationAction.REGISTER_DENIED
}

internal fun pushRegistration(permissionGranted: Boolean, token: String?): PushDeviceRegistration =
    when {
        !permissionGranted -> PushDeviceRegistration(permission = "denied")
        token.isNullOrBlank() -> PushDeviceRegistration(permission = "unknown")
        else -> PushDeviceRegistration(token = token, permission = "granted")
    }
