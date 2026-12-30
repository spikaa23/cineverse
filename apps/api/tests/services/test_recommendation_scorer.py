from decimal import Decimal

from app.infrastructure.models.library import MediaStatus
from app.infrastructure.repositories.recommendation import TasteSignalData
from app.infrastructure.tmdb.schemas import TMDBMovieSummaryDTO
from app.services.recommendation_scorer import RecommendationScorer


def _movie(
    tmdb_id: int,
    title: str,
    genre_ids: list[int],
    vote_average: str,
    popularity: str = "100.0",
) -> TMDBMovieSummaryDTO:
    """Helper constructing a minimal TMDBMovieSummaryDTO for scorer unit tests"""
    return TMDBMovieSummaryDTO(
        id=tmdb_id,
        title=title,
        genre_ids=genre_ids,
        vote_average=Decimal(vote_average),
        popularity=Decimal(popularity),
    )


def test_scorer_penalizes_disliked_genres_and_matches_analytical_trace() -> None:
    """Verify L2-normalized cosine scoring matches the analytical trace."""
    scorer = RecommendationScorer()
    signals = [
        # Interstellar: Sci-Fi (878), Adventure (12), rating=10, favorite -> w = +1.40
        TasteSignalData(
            tmdb_id=157336,
            status=MediaStatus.WATCHED,
            is_favorite=True,
            personal_rating=10,
            genre_ids=(878, 12),
        ),
        # The Conjuring: Horror (27), rating=2 -> w = -0.778
        TasteSignalData(
            tmdb_id=138843,
            status=MediaStatus.WATCHED,
            is_favorite=False,
            personal_rating=2,
            genre_ids=(27,),
        ),
    ]

    profile = scorer.build_taste_profile(signals)
    assert profile.top_genre_ids == (12, 878)
    assert profile.normalized_weights[27] < 0.0
    assert profile.exclude_tmdb_ids == frozenset({157336, 138843})

    candidates = [
        _movie(348, "Alien", [878, 27], "8.2"),
        _movie(329865, "Arrival", [878], "7.6"),
        _movie(438631, "Dune", [878, 12], "7.8"),
    ]

    ranked = scorer.score_and_rank(candidates, profile, limit=10)
    assert [item.movie.title for item in ranked] == ["Dune", "Arrival", "Alien"]
    assert [item.match_score for item in ranked] == [91, 81, 67]
    assert ranked[0].matched_genre_ids == (12, 878)
    assert ranked[2].matched_genre_ids == (878,)


def test_scorer_excludes_library_movies_and_deduplicates_candidates() -> None:
    """Verify movies already in library and duplicate TMDB IDs are filtered out"""
    scorer = RecommendationScorer()
    signals = [
        TasteSignalData(
            tmdb_id=157336,
            status=MediaStatus.WATCHED,
            is_favorite=False,
            personal_rating=9,
            genre_ids=(878,),
        ),
    ]
    profile = scorer.build_taste_profile(signals)

    candidates = [
        _movie(157336, "Interstellar", [878], "8.4"),
        _movie(438631, "Dune", [878], "7.8"),
        _movie(438631, "Dune (duplicate from page 2)", [878], "7.8"),
    ]

    ranked = scorer.score_and_rank(candidates, profile, limit=10)
    assert [item.movie.id for item in ranked] == [438631]


def test_scorer_returns_empty_top_genres_when_all_signals_are_negative() -> None:
    """Verify purely negative ratings produce no positive top genres (triggers cold start)"""
    scorer = RecommendationScorer()
    signals = [
        TasteSignalData(
            tmdb_id=138843,
            status=MediaStatus.WATCHED,
            is_favorite=False,
            personal_rating=1,
            genre_ids=(27,),
        ),
    ]

    profile = scorer.build_taste_profile(signals)
    assert profile.top_genre_ids == ()
    assert profile.exclude_tmdb_ids == frozenset({138843})
