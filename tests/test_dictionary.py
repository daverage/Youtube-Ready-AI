

def test_capitalised_correction_keeps_its_own_spelling():
    from youtube_ready.dictionary import _apply_to_text

    fixes = {"emea": "Enya", "x5": "XVive", "jiraffe": "giraffe"}
    assert _apply_to_text("this is the EMEA Inspire, a x5 and a Jiraffe", fixes) == "this is the Enya Inspire, a XVive and a Giraffe"
