@file:UseSerializers(InstantSerializer::class, UuidSerializer::class)

package ru.miveralta.assistant.api.model

import java.time.Instant
import java.util.UUID
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.UseSerializers

@Serializable
enum class TMDBType {
    @SerialName("movie") MOVIE,
    @SerialName("tv") TV,
}

@Serializable
enum class MovieCategory {
    @SerialName("kids_series") KIDS_SERIES,
    @SerialName("adult_series") ADULT_SERIES,
    @SerialName("family_movie") FAMILY_MOVIE,
    @SerialName("adult_movie") ADULT_MOVIE,
    @SerialName("cartoon") CARTOON,
}

@Serializable
data class TMDBCandidate(
    val tmdbId: Int,
    val tmdbType: TMDBType,
    val title: String,
    val year: Int? = null,
    val overview: String? = null,
    val posterUrl: String? = null,
)

@Serializable
data class MovieSafeAddRequest(
    val tmdbId: Int,
    val tmdbType: TMDBType,
    val category: MovieCategory,
    val cartoonSubtype: String? = null,
)

@Serializable
data class MovieSafeAddResult(
    val mediaId: UUID,
    val created: Boolean,
    val canonicalUrl: String,
)

@Serializable
data class MovieSearchResult(
    val candidate: TMDBCandidate,
    val existing: MovieSafeAddResult? = null,
)

@Serializable
enum class MovieConfirmationStatus {
    @SerialName("pending") PENDING,
    @SerialName("succeeded") SUCCEEDED,
    @SerialName("cancelled") CANCELLED,
    @SerialName("expired") EXPIRED,
}

@Serializable
data class MovieConfirmation(
    val id: UUID,
    val tmdbId: Int,
    val tmdbType: TMDBType,
    val category: MovieCategory,
    val cartoonSubtype: String? = null,
    val status: MovieConfirmationStatus,
    val actionDigest: String,
    val expiresAt: Instant,
    val result: MovieSafeAddResult? = null,
    val failureCode: String? = null,
)

@Serializable
data class MovieConfirmationResolve(val actionDigest: String)
