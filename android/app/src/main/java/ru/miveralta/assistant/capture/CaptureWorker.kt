package ru.miveralta.assistant.capture

import android.content.Context
import androidx.work.CoroutineWorker
import androidx.work.WorkerParameters
import java.io.IOException
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.withContext
import kotlinx.serialization.SerializationException
import ru.miveralta.assistant.AssistantApplication
import ru.miveralta.assistant.api.ApiException
import ru.miveralta.assistant.session.SessionEndedException

class CaptureWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    override suspend fun doWork(): Result = withContext(Dispatchers.IO) {
        val app = applicationContext as AssistantApplication
        val repository = app.captures
        val id = inputData.getString("id")
        if (id == null) {
            repository.recover()
            return@withContext Result.success()
        }
        val owner = app.sessions.session.value?.me?.device?.id
        if (owner == null || owner.toString() != inputData.getString("owner")) return@withContext Result.success()
        val dao = repository.dao
        val row = dao.get(owner.toString(), id) ?: return@withContext Result.success()
        if (row.state !in setOf("queued", "uploading")) return@withContext Result.success()
        dao.update(row.owner, id, "uploading")
        try {
            val serverId = repository.send(owner, row)
            dao.update(row.owner, id, "sent", serverId = serverId.toString())
            repository.clearFiles(owner, id)
            Result.success()
        } catch (e: CancellationException) {
            withContext(NonCancellable) { dao.update(row.owner, id, "queued") }
            throw e
        } catch (_: SessionEndedException) {
            dao.update(row.owner, id, "queued")
            Result.success()
        } catch (e: CaptureInputException) {
            fail(row, e.problem)
        } catch (e: ApiException) {
            when {
                e.status == 413 -> fail(row, CaptureProblem.TOO_LARGE)
                e.status == 415 -> fail(row, CaptureProblem.UNSUPPORTED)
                e.status == 408 || e.status == 429 || e.status >= 500 -> retry(row)
                else -> fail(row, CaptureProblem.SEND_FAILED)
            }
        } catch (_: IOException) {
            retry(row)
        } catch (_: SerializationException) {
            fail(row, CaptureProblem.SEND_FAILED)
        }
    }

    private suspend fun retry(row: PendingCapture): Result {
        if (runAttemptCount >= 4) return fail(row, CaptureProblem.SEND_FAILED)
        (applicationContext as AssistantApplication).captures.dao.update(row.owner, row.id, "queued")
        return Result.retry()
    }

    private suspend fun fail(row: PendingCapture, problem: CaptureProblem): Result {
        (applicationContext as AssistantApplication).captures.dao.update(row.owner, row.id, "failed", problem.name)
        return Result.success()
    }
}
