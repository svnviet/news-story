"""Vietnamese-language constants for rule-based normalization/entity extraction.

Dependency-light by design (mirrors model_category/normalization.py's approach):
no underthesea/keybert model download, just regex + small hand-built lists.
"""

# A compact Vietnamese stopword list -- not exhaustive, tuned for headline/summary text
# rather than long-form prose. Used only when computing token-overlap similarity, never
# applied to title_raw/summary_raw themselves (§4 last bullet: never mutate the raw fields).
VN_STOPWORDS = frozenset("""
    và là của có cho không đã sẽ đang được các những này đó khi để mà với
    trong ngoài trên dưới từ đến theo về như hay hoặc nhưng nếu thì cũng
    rất còn chỉ vẫn phải nên bị bởi vì do tại nơi sau trước giữa cùng
    một hai ba các những mỗi mọi tất cả nhiều ít
    tôi bạn anh chị em ông bà chúng ta họ nó
    ạ à ừ nhé nha thôi vậy đây kia ấy này nọ
    là gì sao nào đâu ai
    theo đó cho biết cho hay
    """.split())

# Regex-safe title/role prefixes preceding a capitalized-word run -> "people" entity.
PERSON_TITLE_PREFIXES = (
    "Bác",
    "Ông",
    "Bà",
    "Anh",
    "Chị",
    "Chủ tịch",
    "Phó Chủ tịch",
    "Thủ tướng",
    "Phó Thủ tướng",
    "Bộ trưởng",
    "Thứ trưởng",
    "Giám đốc",
    "Phó Giám đốc",
    "Tổng Giám đốc",
    "Chủ nhiệm",
    "Thường trực Ban Bí thư",
    "Tổng Bí thư",
    "Bí thư",
    "Phó Bí thư",
    "Trưởng Ban",
    "Chánh án",
    "Viện trưởng",
    "Đại sứ",
    "Đại tướng",
    "Thượng tướng",
    "Trung tướng",
    "Thiếu tướng",
    "Đại tá",
    "Thượng tá",
    "Trung tá",
    "Thiếu tá",
    "Tiến sĩ",
    "Bác sĩ",
    "Luật sư",
    "Giáo sư",
)

# Phrases that extend a title prefix's ROLE span (not the person's name) when they sit
# between the prefix and the name, e.g. "Chủ tịch Quốc hội Trần Thanh Mẫn" -> role="Chủ
# tịch Quốc hội", name="Trần Thanh Mẫn". Without this, PatternProvider._people's
# capitalized-word-run name regex stops at the first lowercase interior word ("hội") and
# mistakes the truncated fragment ("Quốc") for the person's name.
#
# Entries must be the full continuation phrase, not a bare country/place/org name that is
# itself a real standalone entity: "Lào" on its own is a LOCATION and must stay eligible to
# resolve as one wherever it appears standing alone, so it is only listed here bound to
# "Quốc hội" ("Quốc hội Lào" = the Lao National Assembly), never as a freestanding word any
# title could absorb. Longest entries are tried first (see _role_continuation_alt), so
# "Quốc hội Lào" wins over plain "Quốc hội" when both could match. A word that is only ever
# a modifier -- never itself a standalone person/org/location, e.g. "Trung ương" (central),
# "Khoa học" (science), "Văn phòng" (office) -- is safe to list bare instead of bound to one
# specific compound. Add new continuations here as they turn up in production data -- no
# code change needed.
PERSON_ROLE_CONTINUATIONS = (
    "Quốc hội Lào",
    "Quốc hội",
    "nước CHDCND Lào",
    "nước Lào",
    "nước",
    "Chính phủ",
    "Trung ương",
    "Khoa học",
    "Văn phòng",
    "Phủ Thủ tướng",
    "Bộ Tài chính",
    # Full compound body names -- same reasoning as "Quốc hội Lào" above: real,
    # unique official bodies, not a freestanding word another entity could
    # absorb, so listed whole rather than as bare interior words.
    "Ủy ban Trung ương Mặt trận Tổ quốc Việt Nam",
    "Tòa án nhân dân tối cao",
    "Viện kiểm sát nhân dân tối cao",
    # Bare and safe per the convention above -- each is a Party Central
    # Committee department name (Ban Tổ chức/Tuyên giáo/Nội chính/Dân vận
    # Trung ương), never itself a standalone person/org/location, only ever
    # a modifier after "Trưởng Ban ... Trung ương".
    "Tổ chức",
    "Tuyên giáo",
    "Nội chính",
    "Dân vận",
)

# Modifiers that precede a title prefix and belong in the ROLE span, not treated as a
# person's name themselves, e.g. "cố Chủ tịch Quốc hội Lào ..." (late/deceased Chairman of
# the Lao National Assembly) -> role="cố Chủ tịch Quốc hội Lào". Add new leading modifiers
# here as they turn up -- no code change needed.
PERSON_ROLE_PREFIX_MODIFIERS = ("cố",)

# Trailing time words that must not be swept into a captured person name
# (PatternProvider._people).
PERSON_NAME_TRAILING_NOISE = ("sáng", "chiều", "tối", "đêm", "ngày", "hôm")

# Trailing multi-word phrases to strip when a captured name run bleeds into the next
# clause/sentence because the source text has no punctuation between them, e.g.
# "...Phomvihane Thông cáo đặc biệt của..." (missing period before "Thông cáo đặc biệt" =
# "Special Communiqué") captures "Phomvihane Thông" as the name unless "Thông cáo" is
# recognized and trimmed. Phrases here must be at least two words: a *single* word like
# "Thông" must never go in PERSON_NAME_TRAILING_NOISE for this purpose, because standalone
# it can be a real Vietnamese given name (e.g. "Trần Văn Thông") and trimming it
# unconditionally would truncate a real person's name elsewhere in the corpus. A two-word
# phrase like "Thông cáo" or "Chủ tịch" is not a plausible name ending, so it is safe to
# strip as a unit. Add new trailing phrases here as bleed-through cases turn up.
PERSON_NAME_TRAILING_PHRASES = (
    "Thông cáo",
    "Thông báo",
    "Chủ tịch",
)

# Common Vietnamese nouns that are capitalized by journalistic convention (e.g. "Đoàn đại
# biểu" = "the Delegation") and that underthesea's generic NER model -- the lowest-trust
# provider, used only as a secondary signal -- sometimes mistags as PERSON on that basis
# alone. Only applied to NER-only candidates (candidate_sources == ["ner"]); a mention
# corroborated by the dictionary or pattern provider is never blocked by this list. Add new
# false positives here as they turn up.
PERSON_NER_BLOCKLIST = ("Đoàn", "TTXVN", "Báo Nhân Dân")

# Lowercase interior words allowed inside an organization span without breaking it, e.g.
# "Bo Tai chinh va Ngan hang Nha nuoc" (see PatternProvider._organizations docstring for the
# gazetteer-vs-regex tradeoff this list works around). Add new connectors here as they turn
# up -- no code change needed.
ORGANIZATION_CONNECTORS = (
    "vụ",
    "hội",
    "chính",
    "quyền",
    "tra",
    "hành",
    "chấp",
    "và",
    "lệnh",
    "thành",
    "phố",
    "tỉnh",
    "giao",
)

# Suffix/prefix keywords that mark a capitalized run as an "organizations" entity.
ORGANIZATION_KEYWORDS = (
    "Ban Chấp hành Trung ương",
    "Ban Chấp hành",
    "Trung ương Đảng",
    "Đảng Cộng sản Việt Nam",
    "Cơ quan",
    "Công ty",
    "Tập đoàn",
    "Ngân hàng",
    "Bệnh viện",
    "Trường",
    "Đại học",
    "Sở",
    "Bộ",
    "Ủy ban",
    "UBND",
    "HĐND",
    "Tổng cục",
    "Cục",
    "Viện",
    "Sở Giao thông",
    "Công an",
    "Tòa án",
    "Viện kiểm sát",
    "Quốc hội",
    "Chính phủ",
    "Đảng",
    "Hiệp hội",
)

# Small gazetteer of VN provinces/major cities -> "locations" entity.
VN_PROVINCES = (
    "Hà Nội",
    "TP.HCM",
    "TP HCM",
    "Thành phố Hồ Chí Minh",
    "Hồ Chí Minh",
    "Hải Phòng",
    "Đà Nẵng",
    "Cần Thơ",
    "An Giang",
    "Bà Rịa - Vũng Tàu",
    "Bắc Giang",
    "Bắc Kạn",
    "Bạc Liêu",
    "Bắc Ninh",
    "Bến Tre",
    "Bình Định",
    "Bình Dương",
    "Bình Phước",
    "Bình Thuận",
    "Cà Mau",
    "Cao Bằng",
    "Đắk Lắk",
    "Đắk Nông",
    "Điện Biên",
    "Đồng Nai",
    "Đồng Tháp",
    "Gia Lai",
    "Hà Giang",
    "Hà Nam",
    "Hà Tĩnh",
    "Hải Dương",
    "Hậu Giang",
    "Hòa Bình",
    "Hưng Yên",
    "Khánh Hòa",
    "Kiên Giang",
    "Kon Tum",
    "Lai Châu",
    "Lâm Đồng",
    "Lạng Sơn",
    "Lào Cai",
    "Long An",
    "Nam Định",
    "Nghệ An",
    "Ninh Bình",
    "Ninh Thuận",
    "Phú Thọ",
    "Phú Yên",
    "Quảng Bình",
    "Quảng Nam",
    "Quảng Ngãi",
    "Quảng Ninh",
    "Quảng Trị",
    "Sóc Trăng",
    "Sơn La",
    "Tây Ninh",
    "Thái Bình",
    "Thái Nguyên",
    "Thanh Hóa",
    "Thừa Thiên Huế",
    "Huế",
    "Tiền Giang",
    "Trà Vinh",
    "Tuyên Quang",
    "Vĩnh Long",
    "Vĩnh Phúc",
    "Yên Bái",
)

# Vietnamese number words -> digit, for "mười người" == "10 người" normalization (§11.4).
VN_NUMBER_WORDS = {
    "không": 0,
    "một": 1,
    "hai": 2,
    "ba": 3,
    "bốn": 4,
    "tư": 4,
    "năm": 5,
    "lăm": 5,
    "sáu": 6,
    "bảy": 7,
    "bẩy": 7,
    "tám": 8,
    "chín": 9,
    "mười": 10,
}

CURRENCY_SYMBOLS = ("đồng", "VNĐ", "VND", "USD", "$", "triệu", "tỷ", "nghìn", "ngàn")

# Words/phrases that mark a sentence as advertising/navigation rather than informative content.
AD_SENTENCE_MARKERS = (
    "xem thêm",
    "đọc thêm",
    "click",
    "bấm vào",
    "tải app",
    "đăng ký",
    "quảng cáo",
    "liên hệ quảng cáo",
)

# Regex-safe predicate keywords that signal a possible fact statement worth extracting.
FACT_PREDICATE_KEYWORDS = (
    "cho biết",
    "thông báo",
    "xác nhận",
    "xác định",
    "công bố",
    "ghi nhận",
    "tuyên bố",
    "quyết định",
    "kỷ luật",
    "yêu cầu",
    "đề nghị",
    "cảnh báo",
    "dự kiến",
    "tạm đóng",
    "tạm dừng",
    "khởi tố",
    "vi phạm",
    "chiếm đoạt",
    "bắt giữ",
    "tử vong",
    "thiệt hại",
    "sơ tán",
    "khai mạc",
    "bế mạc",
    "diễn ra",
    "tham dự",
    "chủ trì",
    "huy động",
    "hỗ trợ",
    "phê duyệt",
    "thông qua",
    "ban hành",
    "đề xuất",
    "xử phạt",
    "phát hiện",
    "cấp cứu",
    "sản xuất",
    "triển khai",
    "chuyển giao",
    "chuyển",
    "tăng",
    "giảm",
    "đạt",
)
