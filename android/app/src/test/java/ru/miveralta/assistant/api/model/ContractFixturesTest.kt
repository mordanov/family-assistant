package ru.miveralta.assistant.api.model

import java.io.File
import kotlinx.serialization.KSerializer
import kotlinx.serialization.builtins.ListSerializer
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** Every member-side step in contracts/fixtures must decode strictly into an Android model. */
class ContractFixturesTest {
    private val models: Map<String, KSerializer<*>> = mapOf(
        "ErrorEnvelope" to ErrorEnvelope.serializer(),
        "EnrollmentCreateRequest" to EnrollmentCreateRequest.serializer(),
        "EnrollmentChallenge" to EnrollmentChallenge.serializer(),
        "EnrollmentStatusResponse" to EnrollmentStatusResponse.serializer(),
        "DeviceSession" to DeviceSession.serializer(),
        "RefreshRequest" to RefreshRequest.serializer(),
        "Me" to Me.serializer(),
        "FamilySummary" to FamilySummary.serializer(),
        "FamilyMember" to FamilyMember.serializer(),
        "FamilySettings" to FamilySettings.serializer(),
        "Attachment" to Attachment.serializer(),
        "CaptureCreate" to CaptureCreate.serializer(),
        "Capture" to Capture.serializer(),
        "CapturePatch" to CapturePatch.serializer(),
        "SearchHit" to SearchHit.serializer(),
        "Conversation" to Conversation.serializer(),
        "Message" to Message.serializer(),
        "ActionResult" to ActionResult.serializer(),
        "Interaction" to Interaction.serializer(),
        "ResolveRequest" to ResolveRequest.serializer(),
        "ActionRecord" to ActionRecord.serializer(),
        "IntegrationStatus" to IntegrationStatus.serializer(),
        "Idea" to Idea.serializer(),
        "IdeaCreate" to IdeaCreate.serializer(),
        "Trip" to Trip.serializer(),
        "TripCreate" to TripCreate.serializer(),
        "TripDateChange" to TripDateChange.serializer(),
        "Task" to Task.serializer(),
        "TaskCreate" to TaskCreate.serializer(),
        "ShoppingItem" to ShoppingItem.serializer(),
        "ShoppingItemCreate" to ShoppingItemCreate.serializer(),
        "ReminderView" to Reminder.serializer(),
        "ReminderAction" to ReminderAction.serializer(),
        "NotificationPreferenceView" to NotificationPreferences.serializer(),
        "PushDeviceRegistration" to PushDeviceRegistration.serializer(),
        "PushDeviceRegistrationView" to PushDeviceRegistrationView.serializer(),
        "NotificationHistoryItem" to NotificationHistoryItem.serializer(),
        "RecipeDraftView" to RecipeDraft.serializer(),
        "KitchenRecipeRef" to KitchenRecipeRef.serializer(),
        "KitchenRecipeDetails" to KitchenRecipeDetails.serializer(),
        "RecipeRefreshView" to RecipeRefreshResult.serializer(),
        "GoogleCalendarEventView" to GoogleCalendarEvent.serializer(),
        "GoogleCalendarActionCreate" to GoogleCalendarActionCreate.serializer(),
        "GoogleCalendarActionView" to GoogleCalendarAction.serializer(),
    )

    private val fixtures: List<File> =
        File(System.getProperty("contracts.fixtures") ?: error("contracts.fixtures not set"))
            .listFiles { f -> f.extension == "json" }!!.sortedBy { it.name }

    private fun serializerFor(name: String): KSerializer<*> {
        Regex("""Page<(\w+)>""").matchEntire(name)?.let {
            return Page.serializer(serializerFor(it.groupValues[1]))
        }
        Regex("""List<(\w+)>""").matchEntire(name)?.let {
            return ListSerializer(serializerFor(it.groupValues[1]))
        }
        return models[name] ?: throw AssertionError("Android has no model for contract type $name")
    }

    @Suppress("UNCHECKED_CAST")
    private fun roundTrip(json: Json, serializer: KSerializer<*>, text: String) {
        val s = serializer as KSerializer<Any?>
        val decoded = json.decodeFromString(s, text)
        assertEquals(decoded, json.decodeFromString(s, json.encodeToString(s, decoded)))
    }

    @Test
    fun memberFixturesDecodeStrictlyAndRoundTrip() {
        var steps = 0
        for (file in fixtures) {
            val flow = Json.parseToJsonElement(file.readText()).jsonObject
            if (flow["side"]!!.jsonPrimitive.content != "member") continue
            for (step in flow["steps"]!!.jsonArray.map { it.jsonObject }) {
                val label = "${file.name}: ${step["name"]!!.jsonPrimitive.content}"
                val text = step["json"].toString()
                try {
                    roundTrip(ApiJson.strict, serializerFor(step["model"]!!.jsonPrimitive.content), text)
                    roundTrip(ApiJson.lenient, serializerFor(step["model"]!!.jsonPrimitive.content), text)
                } catch (e: Exception) {
                    throw AssertionError("$label: ${e.message}", e)
                }
                steps++
            }
        }
        assertTrue("no member fixtures found", steps > 20)
    }

    @Test
    fun lenientJsonIgnoresAdditiveFields() {
        val text = """{"id":"0193a1b2-0000-7000-8000-000000000002","display_name":"Маша","added_later":1}"""
        assertEquals("Маша", ApiJson.lenient.decodeFromString(FamilyMember.serializer(), text).displayName)
    }

    @Test
    fun capturePatchCannotCarryOriginalContent() {
        val encoded = ApiJson.strict.encodeToJsonElement(CapturePatch.serializer(), CapturePatch(Visibility.PRIVATE))
        assertEquals(setOf("visibility"), (encoded as JsonObject).keys)
    }
}
