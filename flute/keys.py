"""B 尾长笛可视化按键 ID 与标定顺序（与指法表、标定工具共用）。"""

# 标定与绘制顺序（建议按长笛从左到右）
CALIBRATION_ORDER = [
    ("lh_0", "左手大拇指 B 键"),
    ("lh_0b", "左手大拇指 Bb 键"),
    ("lh_1", "左手食指孔"),
    ("lh_2", "左手中指孔"),
    ("lh_3", "左手无名指孔"),
    ("lh_gs", "G# 键（杠杆）"),
    ("rh_1", "右手食指孔"),
    ("rh_2", "右手中指孔"),
    ("rh_3", "右手无名指孔"),
    ("trill_1", "颤音键 1（靠左）"),
    ("trill_2", "颤音键 2"),
    ("fj_ds", "尾管 D#（泪滴/滚轮）"),
    ("fj_cs", "尾管 C#"),
    ("fj_c", "尾管 C"),
    ("fj_b", "尾管 B"),
    ("fj_gizmo", "Gizmo 键"),
]

KEY_IDS = [k for k, _ in CALIBRATION_ORDER]

KEY_LABEL = dict(CALIBRATION_ORDER)
