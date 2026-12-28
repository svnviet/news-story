"""Names known independently of story-api: the 34 provinces and cities and the
central ministries after the 2025 reorganisation. Written from model knowledge;
a person should confirm them once."""

PROVINCES = """Hà Nội|Huế|Lai Châu|Điện Biên|Sơn La|Lạng Sơn|Quảng Ninh|Thanh Hóa|Nghệ An|Hà Tĩnh|Cao Bằng|
Tuyên Quang|Lào Cai|Thái Nguyên|Phú Thọ|Bắc Ninh|Hưng Yên|Hải Phòng|Ninh Bình|Quảng Trị|Đà Nẵng|Quảng Ngãi|
Gia Lai|Khánh Hòa|Lâm Đồng|Đắk Lắk|TP.HCM|Đồng Nai|Tây Ninh|Cần Thơ|Vĩnh Long|Đồng Tháp|Cà Mau|An Giang"""

MINISTRIES = """Bộ Quốc phòng|Bộ Công an|Bộ Ngoại giao|Bộ Nội vụ|Bộ Tư pháp|Bộ Tài chính|Bộ Công Thương|
Bộ Nông nghiệp và Môi trường|Bộ Xây dựng|Bộ Văn hóa, Thể thao và Du lịch|Bộ Khoa học và Công nghệ|
Bộ Giáo dục và Đào tạo|Bộ Y tế|Bộ Dân tộc và Tôn giáo|Thanh tra Chính phủ|Ngân hàng Nhà nước|Văn phòng Chính phủ"""

ALIASES = {"TP HCM": "TP.HCM", "TPHCM": "TP.HCM", "Thành phố Hồ Chí Minh": "TP.HCM",
           "Bộ GD&ĐT": "Bộ Giáo dục và Đào tạo", "Bộ VHTTDL": "Bộ Văn hóa, Thể thao và Du lịch",
           "Bộ NN&MT": "Bộ Nông nghiệp và Môi trường", "Bộ KH&CN": "Bộ Khoa học và Công nghệ"}


def names() -> list[tuple[str, str, str]]:
    """``(name, type, canonical)``."""
    listed = [(n.strip(), kind, n.strip()) for kind, block in
              (("LOCATION", PROVINCES), ("ORGANIZATION", MINISTRIES)) for n in block.split("|") if n.strip()]
    kinds = {name: kind for name, kind, _ in listed}
    return listed + [(alias, kinds[c], c) for alias, c in ALIASES.items()]
