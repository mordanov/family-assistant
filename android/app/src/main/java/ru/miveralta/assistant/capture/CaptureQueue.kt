package ru.miveralta.assistant.capture

import androidx.room.Dao
import androidx.room.Database
import androidx.room.Entity
import androidx.room.Index
import androidx.room.Insert
import androidx.room.PrimaryKey
import androidx.room.Query
import androidx.room.RoomDatabase
import java.time.Instant
import java.util.UUID
import kotlinx.coroutines.flow.Flow
import kotlinx.serialization.json.Json
import ru.miveralta.assistant.api.model.CaptureCreate
import ru.miveralta.assistant.api.model.CaptureSource

@Entity(indices = [Index("owner")])
data class PendingCapture(
    @PrimaryKey val id: String,
    val owner: String,
    val source: String,
    val text: String?,
    val url: String?,
    val createdAt: String,
    val attachments: String,
    val state: String = "queued",
    val problem: String? = null,
    val serverId: String? = null,
    val uploaded: String = "[]",
)

@Dao
internal interface CaptureDao {
    @Insert suspend fun insert(capture: PendingCapture)

    @Query("SELECT * FROM PendingCapture WHERE owner = :owner ORDER BY rowid DESC")
    fun observe(owner: String): Flow<List<PendingCapture>>

    @Query("SELECT * FROM PendingCapture WHERE owner = :owner AND id = :id")
    suspend fun get(owner: String, id: String): PendingCapture?

    @Query("SELECT id FROM PendingCapture WHERE owner = :owner AND state IN ('queued', 'uploading')")
    suspend fun unsent(owner: String): List<String>

    @Query("DELETE FROM PendingCapture WHERE owner != :activeOwner")
    suspend fun deleteOtherEnrollments(activeOwner: String)

    @Query("UPDATE PendingCapture SET uploaded = :uploaded WHERE owner = :owner AND id = :id")
    suspend fun checkpoint(owner: String, id: String, uploaded: String)

    @Query(
        """UPDATE PendingCapture SET state = :state, problem = :problem, serverId = :serverId
            WHERE owner = :owner AND id = :id AND state != 'sent'""",
    )
    suspend fun update(owner: String, id: String, state: String, problem: String? = null, serverId: String? = null)

    @Query("UPDATE PendingCapture SET state = 'queued', problem = NULL WHERE owner = :owner AND id = :id AND state = 'failed'")
    suspend fun retry(owner: String, id: String): Int
}

@Database(entities = [PendingCapture::class], version = 1, exportSchema = false)
internal abstract class CaptureDatabase : RoomDatabase() {
    abstract fun captures(): CaptureDao
}

internal suspend fun deliverCapture(
    row: PendingCapture,
    upload: suspend (key: String, index: Int, format: AttachmentFormat) -> UUID,
    submit: suspend (key: String, body: CaptureCreate) -> UUID,
    checkpoint: suspend (List<UUID>) -> Unit = {},
): UUID {
    val types = Json.decodeFromString<List<String>>(row.attachments)
    val ids = Json.decodeFromString<List<String>>(row.uploaded).map(UUID::fromString).toMutableList()
    for (index in ids.size until types.size) {
        val key = UUID.nameUUIDFromBytes("${row.id}/attachment/$index".encodeToByteArray())
        ids += upload(key.toString(), index, attachmentFormat(types[index]))
        checkpoint(ids.toList())
    }
    return submit(
        row.id,
        CaptureCreate(
            source = CaptureSource.valueOf(row.source),
            text = row.text,
            url = row.url,
            attachmentIds = ids,
            clientCreatedAt = Instant.parse(row.createdAt),
        ),
    )
}
