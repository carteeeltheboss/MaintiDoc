import pytest

from maintidoc.embeddings import (
    EmbeddingProfile,
    FixtureImageEmbedder,
    FixtureTextEmbedder,
    normalized_vector,
)


def test_profiles_and_fixture_values_are_stable():
    text = FixtureTextEmbedder()
    image = FixtureImageEmbedder()
    assert text.profile.id != image.profile.id
    assert text.encode_query("PX-11") == text.encode_passage("PX-11")
    assert image.encode_image(b"diagram") == image.encode_image(b"diagram")
    assert len(image.encode_image(b"diagram")) == 6
    other = EmbeddingProfile("text", text.profile.model, "2", 4, text.profile.configuration)
    assert other.id != text.profile.id
    assert normalized_vector([3, 4], 2) == pytest.approx((0.6, 0.8))


def test_profile_metadata_and_identity_cannot_drift():
    configuration = {"pooling": {"method": "mean"}}
    profile = EmbeddingProfile("text", "example", "1", 2, configuration)
    profile_id = profile.id
    configuration["pooling"]["method"] = "max"
    exported = profile.configuration
    exported["pooling"]["method"] = "sum"
    assert profile.configuration == {"pooling": {"method": "mean"}}
    assert profile.id == profile_id
    assert EmbeddingProfile("text", "example", "1", 2, configuration).id != profile_id


@pytest.mark.parametrize("values", [[1], [0, 0], [float("nan"), 1], [float("inf"), 1], [True, 1]])
def test_invalid_vectors(values):
    with pytest.raises(ValueError):
        normalized_vector(values, 2)
