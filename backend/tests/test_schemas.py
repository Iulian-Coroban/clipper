from app.schemas import (
    Clip,
    Clips,
    Keyframe,
    Meta,
    Reframe,
    Segment,
    Segments,
    SelectedClip,
    Selection,
    Transcript,
    Word,
)


def test_meta() -> None:
    m = Meta(duration=3640.2, width=1920, height=1080, fps=25.0, has_audio=True)
    assert m.has_audio is True


def test_transcript() -> None:
    t = Transcript(
        language="ro",
        duration=12.5,
        words=[Word(w="Salut", start=0.0, end=0.4, speaker="SPEAKER_00")],
    )
    assert t.words[0].w == "Salut"


def test_segments() -> None:
    s = Segments(
        segments=[Segment(id="seg_0", start=0.0, end=3.2, speaker="SPEAKER_00", text="Salut tuturor.")]
    )
    assert s.segments[0].id == "seg_0"


def test_selection() -> None:
    sel = Selection(
        clips=[
            SelectedClip(
                segments=["seg_0", "seg_1"],
                hook="Nu o să ghiciți ce a urmat.",
                caption="Un moment nebun din episod.",
                hashtags=["#podcast", "#romania"],
                reason="Punch-line neașteptat.",
                score=0.87,
            )
        ]
    )
    assert sel.clips[0].score == 0.87


def test_clips() -> None:
    c = Clips(
        clips=[
            Clip(
                id="clip_0",
                start=0.0,
                end=22.0,
                segments=["seg_0", "seg_1"],
                hook="Nu o să ghiciți ce a urmat.",
                caption="Un moment nebun din episod.",
                hashtags=["#podcast", "#romania"],
                reason="Punch-line neașteptat.",
                score=0.87,
            )
        ]
    )
    assert c.clips[0].id == "clip_0"


def test_reframe() -> None:
    r = Reframe(
        mode="face",
        src_w=1920,
        src_h=1080,
        crop_w=608,
        crop_h=1080,
        keyframes=[Keyframe(t=0.0, x=640.0)],
    )
    assert r.mode == "face"
