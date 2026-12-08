package ru.miveralta.assistant.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.LocalUriHandler
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import java.util.UUID
import kotlinx.coroutines.launch
import ru.miveralta.assistant.AppViewModel
import ru.miveralta.assistant.R
import ru.miveralta.assistant.api.model.MovieCategory
import ru.miveralta.assistant.api.model.MovieConfirmationStatus
import ru.miveralta.assistant.api.model.TMDBCandidate
import ru.miveralta.assistant.api.model.TMDBType

@Composable
internal fun MoviesScreen(owner: UUID, viewModel: AppViewModel, modifier: Modifier = Modifier) {
    val state by viewModel.movies.collectAsState()
    val scope = rememberCoroutineScope()
    val uriHandler = LocalUriHandler.current
    val locale = LocalConfiguration.current.locales[0].language
    val language = if (locale == "ru") "ru-RU" else "en-US"
    var query by remember { mutableStateOf("") }
    var categoryMenuExpanded by remember { mutableStateOf(false) }

    LazyColumn(
        modifier = modifier.fillMaxSize(),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        item {
            Row(
                Modifier.fillMaxWidth().padding(horizontal = 16.dp),
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                OutlinedTextField(
                    value = query,
                    onValueChange = { query = it },
                    label = { Text(stringResource(R.string.movies_search)) },
                    modifier = Modifier.weight(1f),
                    singleLine = true,
                )
                Button(
                    enabled = query.isNotBlank() && !state.loading,
                    onClick = {
                        scope.launch { runCatching { viewModel.searchMovies(owner, query, language) } }
                    },
                ) {
                    Text(stringResource(R.string.action_search))
                }
            }
        }
        if (state.loading) item { Text(stringResource(R.string.movies_searching), Modifier.padding(horizontal = 16.dp)) }
        state.error?.let { error ->
            item { Text(stringResource(R.string.movies_error, error), Modifier.padding(horizontal = 16.dp)) }
        }
        if (!state.loading && state.query.isNotBlank() && state.results.isEmpty() && state.error == null) {
            item { Text(stringResource(R.string.movies_empty), Modifier.padding(horizontal = 16.dp)) }
        }
        items(state.results, key = { "${it.candidate.tmdbType}-${it.candidate.tmdbId}" }) { result ->
            Card(Modifier.fillMaxWidth().padding(horizontal = 16.dp)) {
                Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    MovieCandidateDetails(result.candidate)
                    if (result.existing != null) {
                        Text(stringResource(R.string.movies_already_in_catalog))
                        TextButton(onClick = { uriHandler.openUri(result.existing.canonicalUrl) }) {
                            Text(stringResource(R.string.movies_open_catalog))
                        }
                    } else {
                        TextButton(onClick = { viewModel.selectMovie(owner, result.candidate) }) {
                            Text(stringResource(R.string.movies_select))
                        }
                    }
                }
            }
        }
        state.selected?.let { selected ->
            item {
                Card(Modifier.fillMaxWidth().padding(horizontal = 16.dp)) {
                    Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        Text(stringResource(R.string.movies_review))
                        MovieCandidateDetails(selected)
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            Text(stringResource(R.string.movies_category))
                            TextButton(onClick = { categoryMenuExpanded = true }) {
                                Text(stringResource(state.category.label()))
                            }
                            DropdownMenu(
                                expanded = categoryMenuExpanded,
                                onDismissRequest = { categoryMenuExpanded = false },
                            ) {
                                MovieCategory.entries.forEach { category ->
                                    DropdownMenuItem(
                                        text = { Text(stringResource(category.label())) },
                                        onClick = {
                                            categoryMenuExpanded = false
                                            viewModel.selectMovieCategory(owner, category)
                                        },
                                    )
                                }
                            }
                        }
                        if (state.confirmation == null) {
                            Button(
                                enabled = !state.saving,
                                onClick = { scope.launch { runCatching { viewModel.stageMovie(owner) } } },
                            ) {
                                Text(stringResource(if (state.saving) R.string.movies_saving else R.string.movies_prepare_add))
                            }
                        }
                    }
                }
            }
        }
        state.confirmation?.let { confirmation ->
            item {
                Card(Modifier.fillMaxWidth().padding(horizontal = 16.dp)) {
                    Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        Text(stringResource(R.string.movies_confirmation_title))
                        state.selected?.let { MovieCandidateDetails(it) }
                        Text(stringResource(R.string.movies_confirmation_category, stringResource(confirmation.category.label())))
                        when (confirmation.status) {
                            MovieConfirmationStatus.SUCCEEDED -> {
                                Text(stringResource(R.string.movies_added))
                                confirmation.result?.let { result ->
                                    TextButton(onClick = { uriHandler.openUri(result.canonicalUrl) }) {
                                        Text(stringResource(R.string.movies_open_catalog))
                                    }
                                }
                            }
                            MovieConfirmationStatus.PENDING -> {
                                confirmation.failureCode?.let {
                                    Text(stringResource(R.string.movies_add_failed, it))
                                }
                                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                    Button(
                                        enabled = !state.saving,
                                        onClick = { scope.launch { runCatching { viewModel.confirmMovie(owner) } } },
                                    ) {
                                        Text(stringResource(if (state.saving) R.string.movies_saving else R.string.movies_confirm_add))
                                    }
                                    TextButton(
                                        enabled = !state.saving,
                                        onClick = { scope.launch { runCatching { viewModel.cancelMovie(owner) } } },
                                    ) {
                                        Text(stringResource(R.string.movies_cancel_add))
                                    }
                                }
                            }
                            MovieConfirmationStatus.CANCELLED -> Text(stringResource(R.string.movies_cancelled))
                            MovieConfirmationStatus.EXPIRED ->
                                Text(stringResource(R.string.movies_confirmation_expired))
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun MovieCandidateDetails(candidate: TMDBCandidate) {
    Text(candidate.title, style = androidx.compose.material3.MaterialTheme.typography.titleMedium)
    Text(
        stringResource(
            R.string.movies_candidate_details,
            candidate.year?.toString() ?: stringResource(R.string.movies_year_unknown),
            stringResource(candidate.tmdbType.label()),
        ),
    )
}

private fun TMDBType.label() = when (this) {
    TMDBType.MOVIE -> R.string.movies_type_film
    TMDBType.TV -> R.string.movies_type_series
}

private fun MovieCategory.label() = when (this) {
    MovieCategory.KIDS_SERIES -> R.string.movies_category_kids_series
    MovieCategory.ADULT_SERIES -> R.string.movies_category_adult_series
    MovieCategory.FAMILY_MOVIE -> R.string.movies_category_family_movie
    MovieCategory.ADULT_MOVIE -> R.string.movies_category_adult_movie
    MovieCategory.CARTOON -> R.string.movies_category_cartoon
}
