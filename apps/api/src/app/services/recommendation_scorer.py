import math
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

from app.infrastructure.models.library import MediaStatus
from app.infrastructure.repositories.recommendation import TasteSignalData
from app.infrastructure.tmdb.schemas import TMDBMovieSummaryDTO

RATING_MIDPOINT: Final[float] = 5.5
RATING_HALF_RANGE: Final[float] = 4.5
WATCHED_IMPLICIT_WEIGHT: Final[float] = 0.35
WATCHLIST_IMPLICIT_WEIGHT: Final[float] = 0.20
FAVORITE_BONUS: Final[float] = 0.40

GENRE_SCORE_WEIGHT: Final[float] = 0.70
QUALITY_SCORE_WEIGHT: Final[float] = 0.30
NEUTRAL_QUALITY_SCORE: Final[float] = 0.50
EPSILON: Final[float] = 1e-9


@dataclass(frozen=True, slots=True)
class UserTasteProfile:
    """L2-normalized user taste profile derived from their library entries"""

    normalized_weights: frozendict[int, float]
    top_genre_ids: tuple[int, ...]
    exclude_tmdb_ids: frozenset[int]


@dataclass(frozen=True, slots=True)
class ScoredCandidate:
    """A movie candidate with a recommendation score and matching details"""

    movie: TMDBMovieSummaryDTO
    score: float
    match_score: int
    matched_genre_ids: tuple[int, ...]


class RecommendationScorer:
    @staticmethod
    def compute_signal_weight(signal: TasteSignalData) -> float:
        """Compute the weight of a taste signal based on its type and value"""
        if signal.personal_rating is not None:
            base_weight = (signal.personal_rating - RATING_MIDPOINT) / RATING_HALF_RANGE
        elif signal.status is MediaStatus.WATCHED:
            base_weight = WATCHED_IMPLICIT_WEIGHT
        else:
            base_weight = WATCHLIST_IMPLICIT_WEIGHT

        return base_weight + (FAVORITE_BONUS if signal.is_favorite else 0.0)

    def build_taste_profile(
        self,
        signals: Sequence[TasteSignalData],
        *,
        top_k_genres: int = 3,
    ) -> UserTasteProfile:

        exclude_tmdb_ids = frozenset(signal.tmdb_id for signal in signals)
        raw_weights: defaultdict[int, float] = defaultdict(float)

        for signal in signals:
            weight = self.compute_signal_weight(signal)
            for genre_id in signal.genre_ids:
                raw_weights[genre_id] += weight

        if not raw_weights:
            return UserTasteProfile(
                normalized_weights=frozendict(),
                top_genre_ids=(),
                exclude_tmdb_ids=exclude_tmdb_ids,
            )

        # ‖aᵤ‖₂ = √(∑ aᵤ,g²)
        l2_norm = math.sqrt(sum(weight * weight for weight in raw_weights.values()))
        normalized = frozendict(
            {
                # pyright: ignore[reportCallIssue]
                genre_id: weight / (l2_norm + EPSILON)
                for genre_id, weight in raw_weights.items()
            }
        )

        positive_genres = [
            (genre_id, weight) for genre_id, weight in normalized.items() if weight > 0.0
        ]
        positive_genres.sort(key=lambda pair: (-pair[1], pair[0]))
        top_genre_ids = tuple(genre_id for genre_id, _ in positive_genres[:top_k_genres])

        return UserTasteProfile(
            normalized_weights=normalized,
            top_genre_ids=top_genre_ids,
            exclude_tmdb_ids=exclude_tmdb_ids,
        )

    def score_and_rank(
        self, candidates: Sequence[TMDBMovieSummaryDTO], profile: UserTasteProfile, *, limit: int
    ) -> list[ScoredCandidate]:
        """Deduplicate, score via cosine similarity + quality, and return top-N movies"""
        seen_ids: set[int] = set()
        scored: list[ScoredCandidate] = []

        for candidate in candidates:
            if candidate.id in profile.exclude_tmdb_ids or candidate.id in seen_ids:
                continue
            seen_ids.add(candidate.id)

            genre_ids = candidate.genre_ids
            if genre_ids:
                dot_product = sum(
                    profile.normalized_weights.get(genre_id, 0.0) for genre_id in genre_ids
                )
                cosine = dot_product / (math.sqrt(len(genre_ids)) + EPSILON)
            else:
                cosine = 0.0

            genre_score = min(max((cosine + 1.0) / 2.0, 0.0), 1.0)

            if candidate.vote_average is not None:
                quality_score = min(max(float(candidate.vote_average) / 10.0, 0.0), 1.0)
            else:
                quality_score = NEUTRAL_QUALITY_SCORE

            # S(u, m) = α · S_genre + (1 - α) · S_quality
            final_score = GENRE_SCORE_WEIGHT * genre_score + QUALITY_SCORE_WEIGHT * quality_score
            match_score = round(final_score * 100)

            matched_genre_ids = tuple(
                sorted(
                    (
                        genre_id
                        for genre_id in genre_ids
                        if profile.normalized_weights.get(genre_id, 0.0) > 0.0
                    ),
                    key=lambda gid: (-profile.normalized_weights[gid], gid),
                )
            )

            scored.append(
                ScoredCandidate(
                    movie=candidate,
                    score=final_score,
                    match_score=match_score,
                    matched_genre_ids=matched_genre_ids,
                )
            )

        scored.sort(
            key=lambda item: (
                -item.score,
                -(float(item.movie.popularity) if item.movie.popularity is not None else 0.0),
                item.movie.id,
            )
        )

        return scored[:limit]
