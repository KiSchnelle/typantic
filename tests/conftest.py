"""The suite's own option: ``--rewrite-pages`` writes the pinned pages anew."""


def pytest_addoption(parser):
    parser.addoption(
        "--rewrite-pages",
        action="store_true",
        help="write the pinned pages under tests/pages from the current output",
    )
