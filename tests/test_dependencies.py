def test_download_and_model_packages_import():
    import gallery_dl
    import google.genai
    import groq
    import yt_dlp

    assert gallery_dl
    assert google.genai
    assert groq
    assert yt_dlp
