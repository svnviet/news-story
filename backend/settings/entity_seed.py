"""Starting content of the entity dictionary and the static junk rules.

Everyday additions belong in the ``entity_dictionary`` collection
(``entity_vocab.py``), not here.
"""

_MINISTRIES = (
    "Bộ Công an", "Bộ Quốc phòng", "Bộ Ngoại giao", "Bộ Nội vụ", "Bộ Tư pháp",
    "Bộ Tài chính", "Bộ Công Thương", "Bộ Xây dựng", "Bộ Y tế",
    "Bộ Giáo dục và Đào tạo", "Bộ Khoa học và Công nghệ",
    "Bộ Nông nghiệp và Môi trường", "Bộ Dân tộc và Tôn giáo",
    "Bộ Văn hóa, Thể thao và Du lịch",
)
_BODIES = (
    "Bộ Chính trị", "Ban Bí thư", "Ban Chấp hành Trung ương Đảng", "Quốc hội",
    "Chính phủ", "Ủy ban Thường vụ Quốc hội", "Văn phòng Chính phủ",
    "Ngân hàng Nhà nước", "Thanh tra Chính phủ", "Tòa án nhân dân tối cao",
    "Viện Kiểm sát nhân dân tối cao", "Mặt trận Tổ quốc Việt Nam",
    "Liên Hợp Quốc",
)
# Single names that are unambiguous on their own.
_PEOPLE = ("Trump", "Putin", "Zelensky", "Netanyahu", "Musk", "Messi", "Ronaldo")

SEED_TERMS = [
    {"name": name, "type": "ORGANIZATION"} for name in _MINISTRIES + _BODIES
] + [{"name": name, "type": "PERSON"} for name in _PEOPLE]

# A head word, or a head cut off from the rest of its name.
GENERIC_ORGANIZATIONS = frozenset(
    (
        "Bộ", "Đảng", "UBND", "HĐND", "Công an", "Trường", "Ủy ban", "Cơ quan",
        "Công ty", "Tập đoàn", "Viện", "Sở", "Ban", "Cục", "Tổng cục", "Trung tâm",
        "Ngân hàng", "Bệnh viện", "Đại học", "Tòa án", "Hiệp hội", "Bộ Công",
        "Bộ Chính", "Bộ Quốc", "Trường Đại", "Ủy ban Nhân dân", "Ngân hàng Quốc",
        "Viện Kiểm",
    )
)
# Press bylines and page boilerplate the models read as names.
JUNK_NAMES = frozenset(
    ("VHO", "VTV.vn", "VOV.VN", "Your", "TTO", "PLO", "VGP", "TTXVN/Vietnam+", "Lễ", "Tết")
)
# First syllables of "Bộ Chính trị", "Bộ Quốc phòng", "Thường vụ" and the like.
NOT_PEOPLE = frozenset(("Chính", "Quốc", "Thường", "Tuyên", "UBND", "HĐND", "Bộ Quốc"))
ORGANIZATION_TAIL_WORDS = frozenset(
    ("Giữa", "Với", "Từng", "Ngày", "Tiếp", "Theo", "Trong", "Tại", "Và", "Cho", "Khi", "Sau", "Ông", "Bà")
)
LOCATION_ALIASES = {
    "TPHCM": "TP.HCM",
    "TP HCM": "TP.HCM",
    "TP. HCM": "TP.HCM",
    "Hồ Chí Minh": "TP.HCM",
    "Thành phố Hồ Chí Minh": "TP.HCM",
}
