@file:UseSerializers(InstantSerializer::class, UuidSerializer::class)

package ru.miveralta.assistant.api.model

import java.time.Instant
import java.util.UUID
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.UseSerializers

@Serializable
enum class CaptureSource {
    @SerialName("chat_text") CHAT_TEXT,
    @SerialName("chat_voice") CHAT_VOICE,
    @SerialName("share_text") SHARE_TEXT,
    @SerialName("share_url") SHARE_URL,
    @SerialName("share_file") SHARE_FILE,
}

@Serializable
enum class CaptureStatus {
    @SerialName("received") RECEIVED,
    @SerialName("processing") PROCESSING,
    @SerialName("processed") PROCESSED,
    @SerialName("needs_review") NEEDS_REVIEW,
    @SerialName("failed") FAILED,
}

@Serializable
enum class AttachmentKind {
    @SerialName("audio") AUDIO,
    @SerialName("image") IMAGE,
    @SerialName("file") FILE,
}

@Serializable
data class Attachment(
    val id: UUID,
    val kind: AttachmentKind,
    val mediaType: String,
    val sizeBytes: Long,
    val durationMs: Long? = null,
    val createdAt: Instant,
)

@Serializable
data class CaptureCreate(
    val source: CaptureSource,
    val text: String? = null,
    val url: String? = null,
    val attachmentIds: List<UUID> = emptyList(),
    val conversationId: UUID? = null,
    val visibility: Visibility? = null,
    val clientCreatedAt: Instant,
)

@Serializable
data class CaptureOriginal(val text: String?, val url: String?, val attachments: List<Attachment>)

@Serializable
data class Failure(val code: String, val message: String, val retryable: Boolean)

@Serializable
data class Capture(
    val id: UUID,
    val conversationId: UUID?,
    val source: CaptureSource,
    val original: CaptureOriginal,
    val transcript: String? = null,
    val status: CaptureStatus,
    val visibility: Visibility,
    val failure: Failure? = null,
    val clientCreatedAt: Instant,
    val createdAt: Instant,
    val updatedAt: Instant,
)

/** Only visibility is editable; original content is immutable by contract. */
@Serializable
data class CapturePatch(val visibility: Visibility)

@Serializable
data class SearchRequest(
    val q: String,
    val createdAfter: Instant? = null,
    val createdBefore: Instant? = null,
    val status: CaptureStatus? = null,
    val limit: Int = 20,
    val cursor: String? = null,
)

@Serializable
data class SearchHit(
    val captureId: UUID,
    val title: String,
    val snippet: String,
    val score: Double,
    val createdAt: Instant,
    val record: RecordRef,
    val related: List<RecordRef> = emptyList(),
)

@Serializable
enum class RelationshipType {
    @SerialName("related_to") RELATED_TO,
    @SerialName("part_of") PART_OF,
    @SerialName("follows") FOLLOWS,
}

@Serializable
enum class RelationshipProvenance {
    @SerialName("ai_inferred") AI_INFERRED,
    @SerialName("user_stated") USER_STATED,
}

@Serializable
enum class RelationshipStatus {
    @SerialName("pending") PENDING,
    @SerialName("accepted") ACCEPTED,
    @SerialName("rejected") REJECTED,
    @SerialName("expired") EXPIRED,
}

@Serializable
data class RelationshipSuggestion(
    val id: UUID,
    val source: RecordRef,
    val target: RecordRef,
    val relationType: RelationshipType,
    val rationale: String,
    val confidence: Double,
    val provenance: RelationshipProvenance,
    val model: String,
    val promptVersion: String,
    val status: RelationshipStatus,
    val sourceSeq: Long,
    val targetSeq: Long,
    val createdAt: Instant,
    val resolvedAt: Instant? = null,
)

@Serializable
enum class RelationshipDecision {
    @SerialName("accept") ACCEPT,
    @SerialName("reject") REJECT,
}

@Serializable
data class RelationshipResolveRequest(val decision: RelationshipDecision)

@Serializable
data class Conversation(
    val id: UUID,
    val startedAt: Instant,
    val lastMessageAt: Instant?,
    val lastSeq: Long,
)

@Serializable
sealed interface ActionResult {
    val summary: String

    @Serializable @SerialName("saved")
    data class Saved(
        val intent: String,
        override val summary: String,
        val record: RecordRef,
        val visibility: Visibility,
        val undoAvailable: Boolean,
    ) : ActionResult

    @Serializable @SerialName("already_exists")
    data class AlreadyExists(
        val intent: String,
        override val summary: String,
        val record: RecordRef,
    ) : ActionResult

    @Serializable @SerialName("done")
    data class Done(
        val intent: String,
        override val summary: String,
        val record: RecordRef? = null,
        val undoAvailable: Boolean,
    ) : ActionResult

    @Serializable @SerialName("answer")
    data class Answer(override val summary: String, val citations: List<RecordRef>) : ActionResult

    @Serializable @SerialName("failed")
    data class Failed(
        val intent: String?,
        override val summary: String,
        val failure: Failure,
    ) : ActionResult
}

@Serializable
enum class InteractionType {
    @SerialName("clarification") CLARIFICATION,
    @SerialName("choice") CHOICE,
    @SerialName("confirmation") CONFIRMATION,
}

@Serializable
enum class InteractionStatus {
    @SerialName("pending") PENDING,
    @SerialName("resolved") RESOLVED,
    @SerialName("expired") EXPIRED,
    @SerialName("cancelled") CANCELLED,
}

@Serializable
data class InteractionOption(val id: String, val label: String, val description: String? = null)

@Serializable
data class ActionDetail(val label: String, val value: String)

@Serializable
data class ProposedAction(
    val intent: String,
    val summary: String,
    val details: List<ActionDetail>,
    /** Echo back in [ResolveRequest.Confirm]; a changed action invalidates the confirmation. */
    val actionDigest: String,
)

@Serializable
enum class ResolutionType {
    @SerialName("confirmed") CONFIRMED,
    @SerialName("rejected") REJECTED,
    @SerialName("chosen") CHOSEN,
    @SerialName("answered") ANSWERED,
}

@Serializable
data class Resolution(
    val type: ResolutionType,
    val optionId: String? = null,
    val resolvedAt: Instant,
)

@Serializable
data class Interaction(
    val id: UUID,
    val conversationId: UUID,
    val type: InteractionType,
    val status: InteractionStatus,
    val prompt: String,
    val options: List<InteractionOption> = emptyList(),
    val proposedAction: ProposedAction? = null,
    val resolution: Resolution? = null,
    val createdAt: Instant,
    val expiresAt: Instant,
)

@Serializable
sealed interface ResolveRequest {
    @Serializable @SerialName("confirm")
    data class Confirm(val actionDigest: String) : ResolveRequest

    @Serializable @SerialName("reject")
    data object Reject : ResolveRequest

    @Serializable @SerialName("choose")
    data class Choose(val optionId: String) : ResolveRequest

    @Serializable @SerialName("answer")
    data class Answer(val text: String) : ResolveRequest
}

@Serializable
enum class MessageRole {
    @SerialName("user") USER,
    @SerialName("assistant") ASSISTANT,
}

@Serializable
data class Message(
    val id: UUID,
    val conversationId: UUID,
    val seq: Long,
    val role: MessageRole,
    val createdAt: Instant,
    val text: String?,
    val captureId: UUID? = null,
    val results: List<ActionResult> = emptyList(),
    val interaction: Interaction? = null,
)

@Serializable
enum class ActionStatus {
    @SerialName("awaiting_confirmation") AWAITING_CONFIRMATION,
    @SerialName("executing") EXECUTING,
    @SerialName("succeeded") SUCCEEDED,
    @SerialName("failed") FAILED,
    @SerialName("rejected") REJECTED,
    @SerialName("cancelled") CANCELLED,
}

@Serializable
data class ActionRecord(
    val id: UUID,
    val intent: String,
    val summary: String,
    val status: ActionStatus,
    val interactionId: UUID?,
    val result: ActionResult?,
    val createdAt: Instant,
    val updatedAt: Instant,
)

@Serializable
data class IntegrationStatus(
    val provider: String,
    val scope: String,
    val status: String,
    val accountLabel: String? = null,
    val connectedAt: Instant? = null,
)
