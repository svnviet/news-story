"""Word lists behind pipeline/entity/phrases.py and the NER evidence checks.

When an entity is misread, the fix is normally one more entry here, so that the
rule reads a LONGER phrase: "Hà Nội" -> "Chủ tịch Hà Nội", "Bộ Khoa" -> "Bộ
Khoa học và Công nghệ". No regex needs touching.
"""

# -- places -----------------------------------------------------------------

COUNTRIES = (
    "Việt Nam", "Mỹ", "Hoa Kỳ", "Nga", "Trung Quốc", "Nhật Bản", "Nhật",
    "Hàn Quốc", "Triều Tiên", "Đài Loan", "Hong Kong", "Hồng Kông", "Ấn Độ",
    "Pakistan", "Bangladesh", "Sri Lanka", "Nepal", "Bhutan", "Myanmar",
    "Thái Lan", "Lào", "Campuchia", "Malaysia", "Singapore", "Indonesia",
    "Philippines", "Brunei", "Timor-Leste", "Mông Cổ", "Kazakhstan",
    "Uzbekistan", "Afghanistan", "Iran", "Iraq", "Israel", "Palestine", "Syria",
    "Li Băng", "Lebanon", "Jordan", "Yemen", "Oman", "Qatar", "Kuwait",
    "Bahrain", "UAE", "Ả Rập Xê Út", "Ả rập Xê út", "Saudi Arabia", "Ả Rập Saudi",
    "Thổ Nhĩ Kỳ", "Ukraine", "Ukraina", "Belarus", "Moldova", "Gruzia",
    "Armenia", "Azerbaijan", "Anh", "Pháp", "Đức", "Ý", "Italy", "Italia",
    "Tây Ban Nha", "Bồ Đào Nha", "Hà Lan", "Bỉ", "Thụy Sĩ", "Thụy Điển",
    "Na Uy", "Đan Mạch", "Phần Lan", "Iceland", "Ireland", "Áo", "Ba Lan",
    "CH Séc", "Séc", "Slovakia", "Hungary", "Romania", "Bulgaria", "Serbia",
    "Croatia", "Slovenia", "Albania", "Hy Lạp", "Estonia", "Latvia", "Litva",
    "Canada", "Mexico", "Cuba", "Brazil", "Argentina", "Chile", "Peru",
    "Colombia", "Venezuela", "Ecuador", "Bolivia", "Paraguay", "Uruguay",
    "Costa Rica", "Panama", "Haiti", "Guyana", "Australia", "Úc",
    "New Zealand", "Ai Cập", "Ma Rốc", "Morocco", "Algeria", "Tunisia",
    "Libya", "Sudan", "Ethiopia", "Kenya", "Nigeria", "Ghana", "Senegal",
    "Nam Phi", "Congo", "Angola", "Uganda", "Mozambique",
)
# Also ordinary words, given names or surnames: a place only after a head word
# ("Thủ tướng Anh", "quân đội Ý"), never on their own.
AMBIGUOUS_COUNTRIES = ("Anh", "Ý", "Áo", "Nga", "Đức", "Mỹ", "Lào", "Pháp", "Úc", "Nhật")

FOREIGN_CITIES = (
    "Bắc Kinh", "Thượng Hải", "Quảng Châu", "Thâm Quyến", "Seoul", "Busan",
    "Tokyo", "Osaka", "Kyoto", "Bangkok", "Pattaya", "Vientiane", "Phnom Penh",
    "Kuala Lumpur", "Jakarta", "Manila", "New Delhi", "Mumbai", "Tehran",
    "Jerusalem", "Tel Aviv", "Gaza", "Baghdad", "Dubai", "Abu Dhabi", "Doha",
    "Istanbul", "Ankara", "Moscow", "Moskva", "Kiev", "Kyiv", "Odessa",
    "Crimea", "Donetsk", "Kharkiv", "London", "Paris", "Berlin", "Munich",
    "Madrid", "Barcelona", "Rome", "Milan", "Brussels", "Geneva", "Vienna",
    "Washington", "New York", "Los Angeles", "Chicago", "Florida", "Texas",
    "California", "Sydney", "Melbourne", "Cairo",
)

# Vietnamese places outside the province list whose first word looks like a
# body ("Trường", "Hội"): never "a school called Sa".
DOMESTIC_PLACES = (
    "Trường Sa", "Hoàng Sa", "Gạc Ma", "Trường Sơn", "Hội An", "Phú Quốc", "Côn Đảo",
    "Đông Nam Á", "Biển Đông", "Đồng bằng sông Cửu Long", "Tây Nguyên",
)
# Also not bodies: given names and streets starting with such a word.
NOT_BODY_NAMES = DOMESTIC_PLACES + (
    "Bộ luật", "Bộ Luật",
    "Trường Giang", "Trường Xuân", "Trường Chinh", "Trường An", "Trường Thành",
)

# A capitalised name after one of these is a place: "phường Cát Lái".
PLACE_HEADS = (
    "phường", "xã", "thị trấn", "thị xã", "huyện", "quận", "tỉnh", "thành phố",
    "TP", "TP.", "thôn", "ấp", "bản", "buôn", "khu phố", "tổ dân phố", "làng",
    "đường", "phố", "ngõ", "hẻm", "quốc lộ", "cao tốc", "đại lộ", "tuyến đường",
    "sông", "suối", "hồ", "núi", "đèo", "đảo", "quần đảo", "vịnh", "biển",
    "eo biển", "bán đảo", "đồng bằng", "rừng", "bãi biển", "cầu", "hầm",
    "sân bay", "cảng", "ga", "bến xe", "cửa khẩu", "quảng trường", "công viên",
    "chợ", "chùa", "đền", "nhà thờ", "sân vận động", "khu đô thị",
    "khu công nghiệp", "KCN", "khu du lịch", "bang", "hạt", "vùng", "thủ đô",
    "miền", "khu vực", "huyện đảo", "làng cổ", "phố đi bộ", "lăng",
)

# "ở Odessa", "đến Stamford Bridge": enough for a fully capitalised name.
PLACE_PREPOSITIONS = ("tại", "ở", "đến", "tới", "về", "qua", "từ", "gần", "rời", "sang", "thuộc")

# -- offices and institutions -----------------------------------------------

# Titles of a person holding an office. Followed by a place or an institution,
# the whole phrase is the person meant: "Chủ tịch Hà Nội".
OFFICE_TITLES = (
    "Chủ tịch nước", "Phó Chủ tịch nước", "Chủ tịch", "Phó Chủ tịch",
    "Phó Chủ tịch Thường trực", "Bí thư", "Phó Bí thư", "Phó Bí thư Thường trực",
    "Tổng Bí thư", "Giám đốc", "Phó Giám đốc", "Tổng Giám đốc",
    "Phó Tổng Giám đốc", "Thủ tướng", "Phó Thủ tướng", "Tổng thống",
    "Phó Tổng thống", "Ngoại trưởng", "Bộ trưởng", "Thứ trưởng", "Quốc vương",
    "Nhà vua", "Đại sứ", "Tổng lãnh sự", "Chánh án", "Phó Chánh án",
    "Viện trưởng", "Phó Viện trưởng", "Cục trưởng", "Phó Cục trưởng",
    "Vụ trưởng", "Tổng cục trưởng", "Chánh Văn phòng", "Chánh Thanh tra",
    "Chủ nhiệm", "Phó Chủ nhiệm", "Trưởng Công an", "Phó Trưởng Công an",
    "Trưởng phòng", "Phó Trưởng phòng", "Trưởng Ban", "Phó Trưởng Ban",
    "Hiệu trưởng", "Phó Hiệu trưởng", "Tư lệnh", "Phó Tư lệnh", "Thị trưởng",
    "Thống đốc", "Phó Thống đốc", "Tổng thư ký", "Người phát ngôn", "Tổng tham mưu trưởng",
    "Chủ tịch Hội đồng quản trị", "Chủ tịch HĐQT", "Chủ tịch HĐTV",
    "Chủ tịch Hội đồng thành viên", "Huấn luyện viên trưởng", "HLV trưởng", "HLV",
)
# "Phu nhân Thủ tướng Thái Lan" is the wife, not the prime minister.
RELATIONS = (
    "Phu nhân", "Phu quân", "Trợ lý", "Cố vấn", "Đại diện", "Thư ký", "Đặc phái viên",
    "Con trai", "Con gái", "Vợ", "Chồng", "Luật sư của", "Người phát ngôn của",
)
# Said of heads of state and government: the only titles after which a one-word
# country counts ("Tổng thống Mỹ", but not "Giám đốc Nga").
STATE_TITLES = (
    "Chủ tịch nước", "Tổng Bí thư", "Thủ tướng", "Phó Thủ tướng", "Tổng thống",
    "Phó Tổng thống", "Ngoại trưởng", "Bộ trưởng", "Thứ trưởng", "Quốc vương",
    "Nhà vua", "Đại sứ", "Người phát ngôn", "Tổng tham mưu trưởng",
)

# Bodies named after the place they serve: "Công an TP.HCM", "Chính phủ Hungary".
PLACED_BODIES = (
    "CSGT", "Đội CSGT", "Trạm CSGT", "Phòng CSGT", "MTTQ", "Ủy ban Nhân dân",
    "Uỷ ban Nhân dân", "LĐLĐ", "Công đoàn", "Công an", "UBND", "HĐND", "Ủy ban nhân dân", "Uỷ ban nhân dân",
    "Hội đồng nhân dân", "TAND", "Tòa án nhân dân", "Toà án nhân dân", "Tòa án",
    "VKSND", "Viện Kiểm sát nhân dân", "Viện kiểm sát nhân dân", "Viện KSND",
    "Viện kiểm sát", "Thành ủy", "Thành uỷ", "Tỉnh ủy", "Tỉnh uỷ", "Huyện ủy",
    "Quận ủy", "Thị ủy", "Đảng ủy", "Đảng uỷ", "Đảng bộ", "Tỉnh đoàn",
    "Thành đoàn", "Bộ Chỉ huy Quân sự", "Bộ Chỉ huy Bộ đội Biên phòng",
    "Bộ đội Biên phòng", "Cảnh sát", "Quân đội", "Chính phủ", "Chính quyền",
    "Quốc hội", "Hạ viện", "Thượng viện", "Nhà Trắng", "Điện Kremlin",
    "Đội tuyển", "Đội tuyển nữ", "Tuyển", "CLB", "Đại sứ quán", "Lãnh sự quán",
    "Tổng lãnh sự quán", "Không quân", "Hải quân", "Lục quân", "Bộ Quốc phòng",
    "Bộ Ngoại giao", "Bộ Nội vụ", "Bộ Tài chính", "Đài Khí tượng Thủy văn",
    "Hội Nông dân", "Hội Nhà báo", "Hội Phụ nữ", "Hội Sinh viên",
    "Đoàn Luật sư", "Liên đoàn Lao động", "Mặt trận Tổ quốc", "Ủy ban MTTQ",
    "Ủy ban Mặt trận Tổ quốc", "Liên đoàn Bóng đá", "Liên đoàn bóng đá",
    "Đại học Quốc gia", "Trường Đại học", "Đại học", "Sở Cảnh sát", "Thuế",
    "Cục Thuế", "Cục Hải quan", "Chi cục Thuế", "Kho bạc Nhà nước",
    "Bảo hiểm xã hội", "Ban Chỉ huy Quân sự",
)
# Of those, the ones also written in lower case in running text.
LOWERCASE_BODIES = (
    "công an", "cảnh sát", "quân đội", "chính phủ", "chính quyền", "quốc hội",
    "hạ viện", "thượng viện", "đội tuyển", "đội tuyển nữ", "tuyển", "hải quân",
    "không quân", "đại sứ quán",
)

# What follows Bộ / Sở / Cục / Vụ / Tổng cục / Phòng: the whole field name.
BODY_FIELDS = (
    "Người có công", "Giáo dục Đào tạo", "An ninh nội địa",
    "Chiến tranh", "Quốc phòng", "An ninh Nội địa", "An ninh Quốc gia", "Dầu mỏ",
    "Giáo dục và Đào tạo", "Giáo dục - Đào tạo", "Giáo dục", "GD-ĐT", "GD&ĐT",
    "GDĐT", "GD-DT", "Khoa học và Công nghệ", "Khoa học - Công nghệ", "KH-CN",
    "KH&CN", "KHCN", "Văn hóa, Thể thao và Du lịch", "Văn hóa Thể thao và Du lịch",
    "Văn hóa và Thể thao", "Văn hóa - Thể thao", "Văn hóa, Thể thao", "VH-TT&DL",
    "VHTTDL", "VH-TT-DL", "VH-TT", "VHTT", "Du lịch", "Y tế",
    "Nông nghiệp và Môi trường", "Nông nghiệp và Phát triển nông thôn",
    "NN&PTNT", "NN-MT", "NN&MT", "Tài nguyên và Môi trường", "TN&MT", "TN-MT",
    "Tài chính", "Kế hoạch và Đầu tư", "KH-ĐT", "KH&ĐT", "Nội vụ", "Ngoại vụ",
    "Tư pháp", "Công Thương", "Công thương", "Xây dựng", "Giao thông Vận tải",
    "Giao thông vận tải", "GTVT", "Quy hoạch - Kiến trúc", "An toàn thực phẩm",
    "Lao động - Thương binh và Xã hội", "Lao động, Thương binh và Xã hội",
    "LĐ-TB&XH", "Thông tin và Truyền thông", "TT-TT", "TT&TT",
    "Dân tộc và Tôn giáo", "Dân tộc", "Công an", "Quốc phòng", "Ngoại giao",
    "Chính trị", "Thương mại", "Năng lượng", "Tư lệnh",
    "Cảnh sát giao thông", "CSGT", "Cảnh sát hình sự", "Cảnh sát kinh tế",
    "Cảnh sát điều tra", "Cảnh sát môi trường", "An ninh mạng", "An ninh điều tra",
    "An ninh mạng và phòng, chống tội phạm sử dụng công nghệ cao",
    "Trồng trọt và Bảo vệ thực vật", "Thú y", "Chăn nuôi", "Thủy sản",
    "Hải quan", "Thuế", "Hàng không Việt Nam", "Đường bộ Việt Nam",
    "Đường sắt Việt Nam", "Hàng hải Việt Nam", "Quản lý Dược",
    "Quản lý khám, chữa bệnh", "Phòng bệnh", "Thi hành án dân sự",
    "Quản lý thị trường", "Di sản văn hóa", "Điện ảnh", "Nghệ thuật biểu diễn",
    "Thống kê", "Khí tượng Thủy văn", "Phát thanh, truyền hình và thông tin điện tử",
    "Giáo dục Mầm non", "Giáo dục Phổ thông", "Giáo dục Đại học",
)

# Bodies written out in full, no place needed.
FIXED_BODIES = (
    "Đảng ủy các cơ quan Đảng Trung ương", "Đảng ủy", "Đảng uỷ", "Đảng bộ",
    "Cục CSGT", "Cơ quan Tình báo Trung ương", "Viện Công tố", "Quốc vụ viện",
    "Chính hiệp", "Tuần duyên", "Lực lượng Vệ binh Cách mạng Hồi giáo",
    "Chính phủ", "Quốc hội", "Đảng và Nhà nước", "Đảng, Nhà nước", "Nhà nước",
    "Đảng Cộng sản Việt Nam", "Đảng Dân chủ", "Đảng Cộng hòa", "Lầu Năm Góc",
    "Bộ Chính trị", "Ban Bí thư", "Ban Chấp hành Trung ương Đảng",
    "Ban Chấp hành Trung ương", "Trung ương Đảng", "Quốc hội Việt Nam",
    "Ủy ban Thường vụ Quốc hội", "Văn phòng Chính phủ", "Văn phòng Quốc hội",
    "Thanh tra Chính phủ", "Tòa án nhân dân tối cao", "TAND Tối cao",
    "TAND tối cao", "Viện Kiểm sát nhân dân tối cao", "VKSND Tối cao",
    "VKSND tối cao", "Ngân hàng Nhà nước Việt Nam", "Ngân hàng Nhà nước",
    "Ủy ban Chứng khoán Nhà nước", "Hội đồng Bảo an Liên Hợp Quốc",
    "Hội đồng Bảo an", "Liên Hợp Quốc", "Liên hợp quốc", "Liên minh châu Âu",
    "Ủy ban châu Âu", "Tổ chức Y tế Thế giới", "Cơ quan Cảnh sát điều tra",
    "Cơ quan CSĐT", "Cơ quan An ninh điều tra", "Thông tấn xã Việt Nam",
    "Đài Truyền hình Việt Nam", "Đài Tiếng nói Việt Nam", "Bộ Tư lệnh Cảnh vệ",
    "Bộ Tổng Tham mưu", "Tổng cục Chính trị", "Hội Nhà báo Việt Nam",
    "Mặt trận Tổ quốc Việt Nam", "Hội Chữ thập đỏ", "Hội Cựu chiến binh",
    "Quân đội nhân dân Việt Nam", "Sở Giao dịch Chứng khoán Việt Nam",
    "Sở Giao dịch Chứng khoán TP.HCM", "Sở Giao dịch Chứng khoán Hà Nội",
)

# Heads whose own name follows, mixing lower and upper case:
# "Công ty cổ phần du lịch Hà Nội", "Bệnh viện Chấn thương Chỉnh hình TP.HCM".
NAMED_BODIES = (
    "Cục", "Sở", "Bộ", "Tổng cục", "Đội CSGT", "Trạm CSGT", "Bộ Chỉ huy", "Bộ Tư lệnh",
    "Ban Chỉ đạo", "Tòa án", "Thư viện", "Cơ quan",
    "Công ty", "Tổng công ty", "Tổng Công ty", "Tập đoàn", "Ngân hàng", "Bệnh viện",
    "Phòng khám", "Trường Đại học", "Trường đại học", "Trường Cao đẳng",
    "Trường cao đẳng", "Trường THPT", "Trường THCS", "Trường Tiểu học",
    "Trường tiểu học", "Trường Mầm non", "Trường mầm non", "Trường Trung học phổ thông",
    "Trường Trung học cơ sở", "Trường Phổ thông", "Trường", "Đại học", "Học viện",
    "Viện", "Trung tâm", "Hiệp hội", "Liên đoàn", "Hội", "Bảo tàng", "Nhà hát",
    "Nhà xuất bản", "NXB", "Báo", "Quỹ", "CLB", "Câu lạc bộ", "Nhà máy",
    "Hợp tác xã", "HTX", "Xí nghiệp", "Chi nhánh", "Ban Quản lý", "Ban quản lý",
    "Văn phòng", "Ủy ban",
)
# Lower-case endings that still belong to the name: "Trung tâm Dữ liệu quốc gia".
NAME_ENDINGS = ("quốc gia", "nhà nước", "nội địa", "nhân dân", "trung ương", "quốc tế", "miền Nam", "miền Bắc")
# Capitalised words that open a new clause, not the next word of a name.
CLAUSE_OPENERS = frozenset(
    "Trong Theo Tại Khi Sau Trước Ngày Tuy Nhưng Và Với Hiện Đến Từ Để Nếu Do Vì "
    "Ông Bà Anh Chị Các Những Mới Đây".split()
)
# Lower-case syllables allowed INSIDE those names. The span always ends on a
# capitalised word, so a trailing verb is never swallowed.
NAME_INNER_WORDS = frozenset(
    "cổ phần một thành viên hữu hạn trách nhiệm tư vấn thiết kế xây dựng đầu "
    "thương mại dịch vụ sản xuất kinh doanh xuất nhập khẩu du lịch vận tải "
    "logistics bất động công nghiệp nghệ thông tin truyền viễn điện lực nước "
    "khí dầu xăng thép than khoáng luyện kim nông lâm thủy hải dược phẩm thực "
    "mỹ y tế khoa học giáo dục đào tạo nhân dân đa quốc gia tế thương chỉnh "
    "hình ung bướu nhi sản phụ tâm thần mắt tai mũi họng răng hàm mặt da liễu "
    "nhiệt đới phổ thông trung cơ sở tiểu mầm non chuyên nội trú dân tộc bán "
    "và của & - chứng khoán bảo hiểm quản lý quỹ phát triển bóng đá nhà báo "
    "văn thơ sĩ luật sư doanh cao tuổi khuyến kiến trúc hóa chất vật liệu máy "
    "môi trường giao đường bộ sắt hàng không cảng biển nhà ở đô thị khu tỉnh "
    "thành phố quận huyện xã phường tài chính tiền phong lâm cây xanh truyện "
    "tranh nghiên cứu ứng dụng kiểm soát bệnh tật phục hồi chức năng lọc hóa "
    "tổng hợp thể thao lao động đoàn cục".split()
)

# Two-syllable words of which only the first is capitalised. Inside a body's
# name the second one is part of it: "Bệnh viện Quân y 175", "Viện Ung thư".
NAME_COMPOUNDS = {
    "Bảo": "hiểm tàng vệ trợ", "Bất": "động", "Bóng": "đá chuyền rổ bàn",
    "Cảnh": "sát vệ", "Cao": "đẳng cấp su", "Chấn": "thương", "Chiến": "lược", "Chống": "độc", "Chỉnh": "hình",
    "Chính": "trị sách", "Chứng": "khoán", "Công": "nghệ nghiệp an thương đoàn trình tố chứng",
    "Cựu": "chiến giáo", "Dân": "chủ tộc quân vận trí phòng số", "Dầu": "khí",
    "Dịch": "vụ", "Du": "lịch", "Dược": "phẩm liệu", "Đa": "khoa", "Đào": "tạo",
    "Đầu": "tư khí", "Địa": "chất ốc", "Điện": "lực ảnh tử", "Điều": "dưỡng tra",
    "Đô": "thị", "Hải": "quân quan sản dương", "Không": "quân gian",
    "Giám": "định", "Giao": "dịch thông", "Hợp": "tác", "Hội": "đồng", "Giáo": "dục chức viên", "Hàn": "lâm",
    "Hàng": "không hải", "Hóa": "chất dầu", "Huyết": "học", "Khám": "phá", "Khảo": "thí cổ",
    "Khí": "tượng", "Khoa": "học", "Khoáng": "sản", "Kiểm": "sát soát toán lâm nghiệm",
    "Kiến": "trúc", "Kinh": "tế doanh", "Kỹ": "thuật năng", "Lao": "động",
    "Liên": "hiệp đoàn minh", "Luật": "sư gia", "Mầm": "non", "Môi": "trường",
    "Mỹ": "thuật phẩm", "Nghệ": "thuật sĩ", "Nghiên": "cứu", "Ngoại": "giao thương ngữ",
    "Nhà": "nước báo văn hát máy", "Nhân": "dân văn quyền", "Nhi": "đồng",
    "Nông": "nghiệp dân thôn lâm sản", "Phát": "triển thanh", "Phân": "tích phối",
    "Phổ": "thông", "Phụ": "nữ sản", "Phục": "vụ hồi", "Quân": "y sự đội khu", "Quản": "lý trị",
    "Quốc": "tế gia phòng hội", "Sân": "khấu", "Sản": "xuất nhi", "Sinh": "viên học thái",
    "Sư": "phạm", "Sức": "khỏe", "Tài": "chính nguyên", "Thanh": "niên tra",
    "Thành": "ủy đoàn", "Thẩm": "mỹ định", "Thầy": "thuốc", "Thể": "thao dục", "Thiếu": "nhi niên",
    "Thống": "kê", "Thông": "tin tấn", "Thú": "y", "Thủy": "lợi sản văn điện",
    "Thực": "phẩm vật", "Thương": "mại binh", "Tiểu": "học", "Tin": "tức học", "Tinh": "hoa", "Tình": "báo", "Thi": "đua hành", "Tim": "mạch",
    "Tỉnh": "ủy đoàn", "Trung": "tâm ương học cấp", "Truyền": "thông hình máu",
    "Tư": "pháp vấn nhân", "Tuyên": "giáo truyền", "Ung": "bướu thư",
    "Ứng": "dụng", "Văn": "hóa phòng học nghệ", "Vận": "tải động hành",
    "Vật": "liệu lý", "Vệ": "sinh", "Viễn": "thông", "Xã": "hội", "Xăng": "dầu",
    "Xây": "dựng lắp", "Xuất": "bản nhập khẩu", "Xúc": "tiến", "Y": "tế dược học khoa",
}

# -- acronyms ---------------------------------------------------------------

# Institutions: full form used as the shared name.
ORG_ACRONYMS = {
    "UBND": "Ủy ban nhân dân", "HĐND": "Hội đồng nhân dân",
    "TAND": "Tòa án nhân dân", "VKSND": "Viện Kiểm sát nhân dân",
    "CSĐT": "Cảnh sát điều tra", "CQĐT": "Cơ quan điều tra",
    "CSGT": "Cảnh sát giao thông", "NHNN": "Ngân hàng Nhà nước",
    "MTTQ": "Mặt trận Tổ quốc", "GD-ĐT": "Giáo dục và Đào tạo",
    "GD&ĐT": "Giáo dục và Đào tạo", "GDĐT": "Giáo dục và Đào tạo",
    "KH-CN": "Khoa học và Công nghệ", "KH&CN": "Khoa học và Công nghệ",
    "KHCN": "Khoa học và Công nghệ", "GTVT": "Giao thông Vận tải",
    "TTXVN": "Thông tấn xã Việt Nam", "VTV": "Đài Truyền hình Việt Nam",
    "VOV": "Đài Tiếng nói Việt Nam", "LHQ": "Liên Hợp Quốc",
    "HĐBA": "Hội đồng Bảo an", "WHO": "Tổ chức Y tế Thế giới",
    "VFF": "Liên đoàn Bóng đá Việt Nam", "AFC": "Liên đoàn Bóng đá châu Á",
    "FIFA": "FIFA", "UEFA": "UEFA", "NASA": "NASA", "FDA": "FDA",
    "UNESCO": "UNESCO", "UNICEF": "UNICEF", "ASEAN": "ASEAN", "EU": "Liên minh châu Âu",
    "NATO": "NATO", "IMF": "IMF", "WB": "Ngân hàng Thế giới", "APEC": "APEC",
    "BIDV": "BIDV", "ACB": "ACB", "SHB": "SHB", "VPBank": "VPBank",
    "MB": "MB", "FLC": "FLC", "HAGL": "Hoàng Anh Gia Lai", "CAHN": "Công an Hà Nội",
    "ACV": "Tổng công ty Cảng hàng không Việt Nam", "EVN": "Tập đoàn Điện lực Việt Nam",
    "PVN": "Tập đoàn Dầu khí Việt Nam", "VNS": "Tổng công ty Thép Việt Nam",
    "HoSE": "Sở Giao dịch Chứng khoán TP.HCM", "HOSE": "Sở Giao dịch Chứng khoán TP.HCM",
    "HNX": "Sở Giao dịch Chứng khoán Hà Nội", "AFP": "AFP", "TASS": "TASS",
    "BBC": "BBC", "CNN": "CNN", "IAEA": "IAEA", "CIA": "CIA", "FBI": "FBI",
    "TNXP": "Thanh niên xung phong",
}
# Well-known names in mixed case the model types PERSON or LOCATION.
KNOWN_ORGS = (
    "Agribank", "Vietcombank", "VietinBank", "Vietinbank", "Techcombank",
    "TPBank", "Sacombank", "VPBank", "Vietlott", "Petrovietnam", "Vingroup",
    "VinFast", "Viettel", "FPT", "Reuters", "REUTERS", "Bloomberg", "Al Jazeera",
    "New York Times", "The Telegraph", "The Guardian", "Nvidia", "OpenAI",
    "Google", "Apple", "Microsoft", "Meta", "Tesla", "Amazon", "Toyota",
    "Samsung", "Disney", "WinCommerce", "Hamas", "Hezbollah", "Chelsea",
    "Arsenal", "Liverpool", "Man United", "Man City", "Real Madrid",
    "Bayern Munich", "Aston Villa", "Newcastle", "Tottenham", "Tuổi Trẻ",
    "Tiền Phong", "Thanh Niên", "VietNamNet", "VnExpress", "Dân Trí",
    "NVIDIA", "Long Châu", "TopCV", "Tencent", "ShopeeFood", "Shopee", "Fire Point", "AMD", "Bitget", "Honda", "Hyundai", "Facebook", "TikTok",
    "YouTube", "Vinatex", "Petrolimex", "Vinachem", "Bamboo Airways", "Vietnam Airlines", "Vietjet", "Moody's",
)
# Academic, artistic and job titles written as letters: a name follows.
TITLE_ACRONYMS = (
    "PGS.TS.BS", "GS.TS.BS", "PGS.TS", "PGS-TS", "PGS, TS", "GS.TS", "GS-TS",
    "GS, TS", "TS.BS", "BS.CKII", "BS.CKI", "BS.CK2", "BS.CK1", "BSCKII",
    "BSCKI", "BSCK2", "BSCK1", "ThS.BS", "TS.LS", "PGS", "GS", "TS", "ThS",
    "BS", "LS", "KTS", "VĐV", "NSND", "NSƯT", "NSUT", "NTK", "HLV", "MC", "PV", "CEO",
    "ĐBQH", "AHLĐ",
)
# Capital letters that never name a person, place or body.
NON_ENTITY_ACRONYMS = frozenset(
    "AI USD VND EUR NDT UAV SUV MPV GDP GRDP CPI FDI ODA CEO CFO LNG LPG VAT "
    "HIV AIDS HPV ADN DNA RNA MRI CT PET MV MC TV PC IT ICT IoT 5G 4G LED LCD "
    "GPS USB SIM OTP QR PIN CCCD CMND VNEID BHXH BHYT BHTN BXH VCK VĐV HLV TTK "
    "NVCC PV BTV SN TT NQ NĐ QĐ TW CP NĐ-CP NQ-CP NQ/TW TT-BYT TT-BGDĐT "
    "TT-BTC QĐ-UBND QĐ-TTG QĐST-DS BGDĐT-GDPT QH15 QH14 II III IV VI VII VIII "
    "IX XI XII XIII XIV XL XXL HĐQT HĐTV BOT BT PPP TNHH TMCP CTCP MTV THPT THCS "
    "ĐH CĐ KCN KTX QL TP TPHCM ATM PCCC CNCH PCCC&CNCH TNGT ĐT OCOP ESG NFT "
    "VIP V.I.P SEA YAYA MAS UFC MMA KOL KOLS XSMB XSMN XSMT ARV COPD ICU TCTD QLDA BVTV "
    "ĐVHC KPI B2B API GPU CPU RAM SSD COVID-19".split()
)

# -- people -----------------------------------------------------------------

# Directly before a name these say "a person follows".
PERSON_CUES = (
    "phu nhân", "bạn gái", "bạn trai", "võ sĩ", "tuyển thủ", "phó tổng thống",
    "siêu mẫu", "nhà sản xuất", "huấn luyện viên", "nhạc trưởng", "biên đạo",
    "nhà thiết kế", "bầu", "sao mai", "streamer", "hot girl", "hotgirl", "MC",
    "ông", "bà", "anh", "chị", "em", "cô", "chú", "bác", "thầy", "cháu", "bé",
    "cụ", "bị can", "bị cáo", "nghi phạm", "nghi can", "đối tượng", "nạn nhân",
    "nhân chứng", "nguyên đơn", "bị đơn", "luật sư", "bác sĩ", "nghệ sĩ",
    "ca sĩ", "diễn viên", "đạo diễn", "nhạc sĩ", "nhà văn", "nhà thơ", "nhà báo",
    "cầu thủ", "tiền đạo", "tiền vệ", "hậu vệ", "thủ môn", "trung vệ", "tài xế",
    "vợ", "chồng", "mẹ", "con trai", "con gái", "người mẫu", "hoa hậu",
    "á hậu", "tỷ phú", "tổng thống", "thủ tướng", "thẩm phán", "giáo sư",
    "tiến sĩ", "đại tá", "thượng tá", "trung tá", "thiếu tá", "đại úy",
    "thượng úy", "trung úy", "thiếu tướng", "trung tướng", "thượng tướng",
    "đại tướng", "chiến sĩ", "vận động viên", "tay vợt", "kỳ thủ", "họa sĩ",
    "bị hại", "rapper", "nam sinh", "nữ sinh", "ngoại trưởng", "đại sứ",
)
# Directly after a name these say "that was a person".
PERSON_VERBS = (
    "cho biết", "nói", "chia sẻ", "khai", "cho rằng", "cho hay", "kể",
    "tuyên bố", "nhấn mạnh", "khẳng định", "bày tỏ", "đề nghị", "phát biểu",
    "bị bắt", "bị khởi tố", "bị tuyên", "bị truy tố", "thừa nhận", "khai nhận",
    "viết", "trả lời", "sinh năm", "qua đời", "tâm sự", "thổ lộ", "lý giải",
    "tiết lộ", "nhận định", "kêu gọi", "đầu thú", "ghi bàn", "bật khóc",
)
# Words that open a sentence or a table row and get tagged as names.
NOT_NAME_WORDS = frozenset(
    "Theo Khép Gói Giải Đề Hệ Web Nhằm Phim Con Dù Heo Clip Your Lệnh Tòa Tết Tổ "
    "Riêng Gom Ngoài Trong Khi Sau Trước Tại Đến Từ Với Và Nếu Vì Do Để Cả Các "
    "Những Một Hai Ba Bốn Năm Sáu Bảy Tám Chín Mười Ngày Tháng Tuần Lễ Nhạc "
    "Giáng Phục Vòng Bảng Lớp Khối Môn Quý Kỳ Phần Chương Điều Khoản Mục Bài "
    "Ảnh Video Nguồn Trang App Camera TikToker YouTuber Zalo Facebook TikTok "
    "YouTube Hollywood Báo Xe Đường Cao Mã Nữ Nam Người Việc Hiện Nay Vào Tuy "
    "Nhưng Mới Cũng Đã Đang Sẽ Không Chưa Luật Bộ Sở Cục Điểm Trại Đền Cánh Mirror Office".split()
)
# Lunar years: "Tết Đinh Mùi" is no Mr Đinh.
LUNAR_YEARS = frozenset(
    f"{stem} {branch}"
    for stem in "Giáp Ất Bính Đinh Mậu Kỷ Canh Tân Nhâm Quý".split()
    for branch in "Tý Sửu Dần Mão Thìn Tỵ Ngọ Mùi Thân Dậu Tuất Hợi".split()
)
