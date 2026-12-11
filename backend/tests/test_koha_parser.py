from app.core.koha_parser import _KohaResultsParser

PAGE = (
    '<div class="title_summary">'
    '<a href="/cgi-bin/koha/opac-detail.pl?biblionumber=42" class="title">Algorithms</a>'
    '<ul class="author resource_list"><li><a>Author Name</a></li></ul>'
    '<div class="results_summary availability"><span>Items available for loan: (1)</span></div>'
    "</div>"
    '<div class="title_summary"><a href="/x?biblionumber=7" class="title">Thermo &amp; Heat</a>'
    '<div class="results_summary availability">Currently on loan</div></div>'
)


def test_parses_records_and_statuses():
    parser = _KohaResultsParser()
    parser.feed(PAGE)
    first, second = parser.results
    assert (first["id"], first["title"], first["author"], first["status"]) == ("42", "Algorithms", "Author Name", "available")
    assert first["url"] == "http://opac.mgcl.iitr.ac.in/cgi-bin/koha/opac-detail.pl?biblionumber=42"
    assert (second["title"], second["status"], second["author"]) == ("Thermo & Heat", "borrowed", "Author not listed")
