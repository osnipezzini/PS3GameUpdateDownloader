from ps3gud.adapters.ps3_ftp import parse_list_line

WEBMAN = [
    ("drwxr-xr-x   1 root  root         4096 Jan 01  2020 dev_hdd0", ("dev_hdd0", True, 4096)),
    (
        "-rw-r--r--   1 root  root       123456 Mar 15 12:30 PARAM.SFO",
        ("PARAM.SFO", False, 123456),
    ),
    (
        "drwxrwxrwx   1 root  root         4096 Dec 31 23:59 My Game [BLUS30443]",
        ("My Game [BLUS30443]", True, 4096),
    ),
    (
        "-rwxrwxrwx 1 ps3 ps3 4700372992 Feb  2  2021 Game Name.iso",
        ("Game Name.iso", False, 4700372992),
    ),
]
IRISMAN = [
    ("drw-rw-rw-   1 ps3 ps3 0 Jan 01 2000 BLES01234", ("BLES01234", True, 0)),
    ("-rw-rw-rw-   1 ps3 ps3 20 Jan 01 2000 a -> b.txt", ("a -> b.txt", False, 20)),
    ("-rw-rw-rw-   ps3 4096 Jan 01 2000 nolinkcount.bin", ("nolinkcount.bin", False, 4096)),
]


def check(cases):
    for line, (name, is_dir, size) in cases:
        e = parse_list_line(line)
        assert e is not None, line
        assert (e.name, e.is_dir, e.size) == (name, is_dir, size), line


def test_webman_lines():
    check(WEBMAN)


def test_irisman_lines():
    e = parse_list_line(IRISMAN[0][0])
    assert (e.name, e.is_dir) == ("BLES01234", True)
    e = parse_list_line("lrwxrwxrwx   1 ps3 ps3 5 Jan 01 2000 link -> /target")
    assert e.name == "link"
    e = parse_list_line(IRISMAN[2][0])
    assert (e.name, e.size) == ("nolinkcount.bin", 4096)


def test_skips_noise():
    for line in [
        "",
        "total 12",
        "drwxr-xr-x 2 r r 0 Jan 01 2000 .",
        "drwxr-xr-x 2 r r 0 Jan 01 2000 ..",
        "garbage",
    ]:
        assert parse_list_line(line) is None


def test_dos_style():
    e = parse_list_line("01-02-20  10:00AM       <DIR>          Games")
    assert (e.name, e.is_dir) == ("Games", True)
    e = parse_list_line("01-02-20  10:00PM              1234 f.pkg")
    assert (e.name, e.size, e.is_dir) == ("f.pkg", 1234, False)
