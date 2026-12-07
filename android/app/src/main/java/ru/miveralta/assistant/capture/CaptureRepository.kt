package ru.miveralta.assistant.capture

import android.net.Uri
import androidx.room.Room
import androidx.work.BackoffPolicy
import androidx.work.Constraints
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.workDataOf
import java.io.File
import java.io.InputStream
import java.time.Instant
import java.util.Locale
import java.util.UUID
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.MultipartBody
import okhttp3.RequestBody.Companion.asRequestBody
import okhttp3.RequestBody.Companion.toRequestBody
import ru.miveralta.assistant.AssistantApplication
import ru.miveralta.assistant.api.model.CaptureSource
import ru.miveralta.assistant.session.SessionEndedException

internal data class CaptureFile(val uri: Uri, val fallbackType: String?)

internal class CaptureRepository(private val app: AssistantApplication) {
    private val db = Room.databaseBuilder(app, CaptureDatabase::class.java, "captures.db").build()
    internal val dao = db.captures()
    private val work by lazy { WorkManager.getInstance(app) }
    private val storage = Mutex()
    private val files = File(app.noBackupFilesDir, "captures")
    private val connected = Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build()

    fun observe(owner: UUID) = dao.observe(owner.toString())

    suspend fun enqueue(
        owner: UUID,
        source: CaptureSource,
        text: String? = null,
        url: String? = null,
        shares: List<CaptureFile> = emptyList(),
        recording: File? = null,
        createdAt: Instant = Instant.now(),
    ) = withContext(Dispatchers.IO) {
        if (text.orEmpty().codePointCount(0, text.orEmpty().length) > MAX_CAPTURE_TEXT ||
            url != null && url.length > 2083 ||
            text.isNullOrBlank() && url == null && shares.isEmpty() && recording == null
        ) throw CaptureInputException(CaptureProblem.INVALID)
        if (shares.size > MAX_ATTACHMENTS) throw CaptureInputException(CaptureProblem.TOO_MANY)
        if (shares.any { it.uri.scheme != "content" }) throw CaptureInputException(CaptureProblem.UNREADABLE)
        requireOwner(owner)
        val id = UUID.randomUUID().toString()
        val directory = directory(owner, id)
        val types = mutableListOf<String>()
        fun add(format: AttachmentFormat, open: () -> InputStream?) {
            directory.mkdirs()
            open()?.use { input ->
                File(directory, types.size.toString()).outputStream().use { output ->
                    copyAttachment(input, output)
                }
            } ?: throw CaptureInputException(CaptureProblem.UNREADABLE)
            types += format.mediaType
        }
        startRecovery()
        var committing = false
        try {
            recording?.let { add(attachmentFormat("audio/mp4"), it::inputStream) }
            for (share in shares) {
                ensureActive()
                val resolver = app.contentResolver
                val type = resolver.getType(share.uri)?.takeUnless { it == "application/octet-stream" }
                add(attachmentFormat(type ?: share.fallbackType)) { resolver.openInputStream(share.uri) }
            }
            ensureActive()
            withContext(NonCancellable) {
                storage.withLock {
                    requireOwner(owner)
                    committing = true
                    dao.insert(PendingCapture(id, owner.toString(), source.name, text, url, createdAt.toString(),
                        Json.encodeToString(types)))
                    schedule(owner, id)
                }
            }
        } finally {
            // After a possibly committed insert, recovery owns the files.
            if (!committing) directory.deleteRecursively()
        }
    }

    suspend fun retry(owner: UUID, id: String) {
        requireOwner(owner)
        if (dao.retry(owner.toString(), id) != 0) schedule(owner, id, ExistingWorkPolicy.APPEND_OR_REPLACE)
    }

    suspend fun recover(): Unit = withContext(Dispatchers.IO) {
        storage.withLock {
            val owner = app.sessions.session.value?.me?.device?.id
            dao.deleteOtherEnrollments(owner?.toString().orEmpty())
            files.listFiles()?.forEach { directory ->
                if (directory.name != owner?.toString()) directory.deleteRecursively()
            }
            if (owner != null) dao.unsent(owner.toString()).forEach { schedule(owner, it) }
        }
    }

    fun startRecovery() {
        work.enqueueUniquePeriodicWork(
            "capture-queue-recovery",
            ExistingPeriodicWorkPolicy.KEEP,
            PeriodicWorkRequestBuilder<CaptureWorker>(15, TimeUnit.MINUTES).setConstraints(connected).build(),
        )
    }

    suspend fun history(owner: UUID, cursor: String?) =
        app.sessions.authorized(owner) { app.api.captures(it, cursor) }

    suspend fun send(owner: UUID, row: PendingCapture): UUID = deliverCapture(
        row,
        upload = { key, index, format ->
            val file = File(directory(owner, row.id), index.toString())
            if (!file.isFile) throw CaptureInputException(CaptureProblem.UNREADABLE)
            val kind = format.kind.name.lowercase(Locale.ROOT).toRequestBody("text/plain".toMediaType())
            val part = MultipartBody.Part.createFormData(
                "file", file.name, file.asRequestBody(format.mediaType.toMediaType()),
            )
            app.sessions.authorized(owner) { app.api.upload(it, key, kind, part) }.id
        },
        submit = { key, body -> app.sessions.authorized(owner) { app.api.capture(it, key, body) }.id },
        checkpoint = { uploaded -> dao.checkpoint(row.owner, row.id, Json.encodeToString(uploaded.map(UUID::toString))) },
    )

    fun clearFiles(owner: UUID, id: String) {
        directory(owner, id).deleteRecursively()
    }

    private fun directory(owner: UUID, id: String) = File(files, "$owner/$id")

    private fun requireOwner(owner: UUID) {
        if (app.sessions.session.value?.me?.device?.id != owner) throw SessionEndedException()
    }

    private fun schedule(owner: UUID, id: String, policy: ExistingWorkPolicy = ExistingWorkPolicy.KEEP) {
        work.enqueueUniqueWork(
            "capture-$id",
            policy,
            OneTimeWorkRequestBuilder<CaptureWorker>()
                .setInputData(workDataOf("owner" to owner.toString(), "id" to id))
                .setConstraints(connected)
                .setBackoffCriteria(BackoffPolicy.EXPONENTIAL, 15, TimeUnit.SECONDS)
                .build(),
        )
    }
}
