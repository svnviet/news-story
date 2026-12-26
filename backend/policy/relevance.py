"""Decide whether a government document affects ordinary citizens.

Topic ids follow the crawler's `gov_items.topic`. When the crawler has not
classified an item yet we fall back to keyword rules. Add a topic by adding
an entry to TOPIC_KEYWORDS; nothing else changes (open/closed).
"""

TOPIC_KEYWORDS: dict[str, tuple[str, ...]] = {
    "tro_cap_an_sinh": ("trợ giúp xã hội", "trợ cấp xã hội", "bảo trợ xã hội", "người cao tuổi", "người khuyết tật", "hộ nghèo"),
    "luong_huu_bao_hiem": ("lương hưu", "bảo hiểm xã hội", "bảo hiểm y tế", "bảo hiểm thất nghiệp", "lương cơ sở", "phụ cấp", "tiền lương"),
    "nguoi_co_cong": ("người có công", "liệt sĩ", "thương binh", "thanh niên xung phong", "ưu đãi người có công"),
    "dat_dai": ("đất đai", "quyền sử dụng đất", "bồi thường, hỗ trợ, tái định cư", "giá đất"),
    "ngan_hang_tai_chinh": (
        "lãi suất", "tín dụng", "thuế thu nhập cá nhân", "thuế giá trị gia tăng", "ngân hàng",
        "thị trường vàng", "vàng miếng", "tỷ giá", "ngoại hối", "chứng khoán", "trái phiếu", "bảo hiểm tiền gửi",
    ),
    # Added later. Whole phrases only: single words ("phí", "điện", "bão",
    # "thuốc") also hit customs forms, nuclear power plans and drug-law texts.
    "giao_duc": (
        "học phí", "tuyển sinh", "thi tốt nghiệp", "giáo viên", "sách giáo khoa", "chương trình giáo dục phổ thông",
    ),
    "y_te": (
        "khám bệnh, chữa bệnh", "khám chữa bệnh", "giá dịch vụ y tế", "viện phí", "vắc xin", "vaccine",
        "an toàn thực phẩm", "bệnh viện", "dịch bệnh",
    ),
    "giao_thong_xu_phat": (
        "giấy phép lái xe", "đăng kiểm", "biển số", "trật tự, an toàn giao thông", "phương tiện giao thông",
        "vi phạm giao thông", "phạt nguội", "nồng độ cồn",
    ),
    "viec_lam_lao_dong": (
        "hợp đồng lao động", "lương tối thiểu", "người lao động", "việc làm", "tuổi nghỉ hưu", "làm thêm giờ",
    ),
    "thue_phi_le_phi": (
        "lệ phí", "phí và lệ phí", "hóa đơn điện tử", "hộ kinh doanh", "miễn thuế", "giảm thuế",
        "thuế thu nhập doanh nghiệp", "thuế tiêu thụ đặc biệt",
    ),
    "dien_nuoc_xang_dau": (
        "giá điện", "giá xăng", "xăng dầu", "giá nước sạch", "bình ổn giá", "giá bán lẻ điện",
    ),
    "nha_o": ("nhà ở xã hội", "nhà ở", "chung cư", "kinh doanh bất động sản", "sổ đỏ"),
    "cu_tru_dinh_danh": (
        "căn cước", "cư trú", "hộ tịch", "định danh điện tử", "hộ chiếu", "khai sinh", "đăng ký kết hôn",
    ),
    "tre_em_gia_dinh": (
        "trẻ em", "bạo lực gia đình", "thai sản", "bình đẳng giới", "hôn nhân và gia đình",
    ),
    "du_lieu_so_an_ninh_mang": (
        "dữ liệu cá nhân", "an ninh mạng", "lừa đảo trực tuyến", "tài sản số", "tiền mã hóa", "thương mại điện tử",
    ),
    "moi_truong_thien_tai": (
        "thiên tai", "ô nhiễm môi trường", "rác thải sinh hoạt", "hỗ trợ khắc phục thiên tai", "bão lũ",
        "ứng phó biến đổi khí hậu",
    ),
    "thu_tuc_hanh_chinh": (
        "dịch vụ công trực tuyến", "thủ tục hành chính", "cắt giảm thủ tục", "giải quyết thủ tục", "một cửa",
    ),
    "xu_phat_hanh_chinh": (
        "xử phạt vi phạm hành chính", "mức phạt", "mức xử phạt", "hành vi bị cấm",
    ),
    "nong_nghiep_nong_thon": (
        "giá nông sản", "hỗ trợ nông dân", "nông thôn mới", "bảo hiểm nông nghiệp", "giá lúa", "giá heo", "giá cà phê",
        "dịch tả lợn châu phi",
    ),
}


# Technical standards name fuel, vehicles and so on without changing anything
# for a citizen.
NOT_CITIZEN_FACING = ("quy chuẩn kỹ thuật",)


def classify_topic(title: str, crawler_topic: str | None, extra_text: str = "") -> str | None:
    """Topic id, or None when the document is not citizen-facing."""
    if crawler_topic:
        return crawler_topic
    haystack = f"{title} {extra_text}".lower()
    if any(phrase in title.lower() for phrase in NOT_CITIZEN_FACING):
        return None
    scores = {
        topic: sum(haystack.count(keyword) for keyword in keywords)
        for topic, keywords in TOPIC_KEYWORDS.items()
    }
    best = max(scores, key=scores.get)
    return best if scores[best] > 0 else None
