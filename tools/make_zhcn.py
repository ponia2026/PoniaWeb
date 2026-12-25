"""由繁中原稿自動轉出簡中譯文（OpenCC tw2sp：台灣繁體 → 大陸簡體＋慣用詞）"""
import json, sys
from pathlib import Path
from opencc import OpenCC
root = Path(__file__).resolve().parent.parent
seg = json.loads((root / "translate" / "segments.json").read_text("utf-8"))
cc = OpenCC("tw2sp")
# Mainland wording fixes (OpenCC leaves some Taiwan-specific terms unconverted)
FIX = {
    "手把": "手柄", "机种": "游戏机", "仿真": "模拟",
    "原代码": "源代码", "接口": "界面",
    "即时存盘": "即时存档", "存盘": "存档",
    "芯片档": "芯片文件", "数据档": "数据文件", "压缩档": "压缩文件", "运行档": "可执行文件",
    "唯读": "只读", "脱机": "离线", "缺省": "默认", "高端：": "进阶：", "数据报": "数据包",
    "身分": "身份", "与你的身份链接": "与你的身份关联", "查找": "查询", "纪录": "记录", "造访": "访问",
    "个人化": "个性化", "本机保存空间": "本地存储空间", "保存空间": "存储空间",
    "自订": "自定义", "隐私权": "隐私", "添加「自动播放": "新增「自动播放", "清单": "列表", "信任列表": "白名单", "重设": "重置",
    "帐号": "账号", "可以链接到你": "可以关联到你", "广告数据链接": "广告数据关联",
    "免权利金": "免版税", "同意画面": "同意界面", "源文件": "原始文件",
}
# Whole-sentence rewrites (ids refer to translate/segments.json)
OVERRIDE = {"408": "PoniaEmu 的游戏机选择界面，支持九种界面语言。"}
def conv(s):
    s = cc.convert(s)
    for a, b in FIX.items():
        s = s.replace(a, b)
    return s
out = {k: OVERRIDE.get(k) or conv(v) for k, v in seg.items()}
# A few spots that need manual correction
fix = {"｜": "｜"}
(root / "translate" / "zh-CN.json").write_text(json.dumps(out, ensure_ascii=False, indent=0), "utf-8")
print(len(out), "segments")
