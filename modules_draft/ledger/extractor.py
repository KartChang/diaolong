"""Incremental chapter-by-chapter story-state extractor (code-first, compact AI packets only where needed)."""
from __future__ import annotations

import re
from collections import Counter
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .schema import (
    AbilityStatState,
    CharacterState,
    ForeshadowingItem,
    ItemState,
    LocationEdge,
    StoryLedger,
    AttributeFact,
    WorldRule,
)

# Common Chinese surnames for lightweight NER without external segmenter
_SURNAMES = set(
    "趙錢孫李周吳鄭王馮陳褚衛蔣沈韓楊朱秦尤許何呂施張孔曹嚴華金魏陶姜"
    "戚謝鄒喻柏水竇章雲蘇潘葛奚范彭郎魯韋昌馬苗鳳花方俞任袁柳酆鮑史唐"
    "費廉岑薛雷賀倪湯滕殷羅畢郝鄔安常樂于時傅皮卞齊康伍余元卜顧孟平黃"
    "和穆蕭尹姚邵湛汪祁毛禹狄米貝明臧計伏成戴談宋茅龐熊紀舒屈項祝董梁"
    "杜阮藍閔席季麻強賈路婁危江童顏郭梅盛林刁鍾徐邱駱高夏蔡田樊胡凌霍"
    "虞萬支柯昝管盧莫經房裘繆干解應宗丁宣賁鄧郁單杭洪包諸左石崔吉鈕龔"
    "程嵇邢滑裴陸榮翁荀羊於惠甄曲家封芮羿儲靳汲邴糜松井段富巫烏焦巴弓"
    "牧隗山谷車侯宓蓬全郗班仰秋仲伊宮寧仇欒暴甘鈄厲戎祖武符劉景詹束龍"
    "葉幸司韶郜黎薊薄印宿白懷蒲邰從鄂索咸籍賴卓藺屠蒙池喬陰鬱胥能蒼雙"
    "聞莘黨翟譚貢勞逄姬申扶堵冉宰酈雍卻璩桑桂濮牛壽通邊扈燕冀郟浦尚農"
    "溫別莊晏柴瞿閻充慕連茹習宦艾魚容向古易慎戈廖庾終暨居衡步都耿滿弘"
    "匡國文寇廣祿闕東歐殳沃利蔚越夔隆師鞏厙聶晁勾敖融冷訾辛闞那簡饒空"
    "曾毋沙乜養鞠須豐巢關蒯相查後荊紅游竺權逯蓋益桓公"
)

_CHAR_STOP = {
    "因為", "所以", "但是", "可是", "然後", "如果", "已經", "沒有", "不是", "這個", "那個",
    "什麼", "怎麼", "一個", "兩個", "三個", "今天", "明天", "昨天", "剛才", "現在", "以後",
    "之前", "之後", "裡面", "外面", "上面", "下面", "前面", "後面", "旁邊", "這裡", "那裡",
    "大家", "自己", "別人", "我們", "你們", "他們", "她們", "先生", "小姐", "師父", "師兄",
    "師姐", "師弟", "師妹", "長老", "宗主", "署長", "副署", "醫院", "大樓", "公司", "手機",
    "時間", "地方", "東西", "事情", "問題", "聲音", "眼睛", "手指", "口袋", "門口", "走廊",
    "馬路", "摩托", "機車", "外送", "訂單", "系統", "任務", "夜市", "鬼市", "靈息", "靈氣",
    "林立", "和平", "安全", "清楚", "明白", "知道", "記得", "覺得", "看見", "聽到", "說話",
    "白霧", "黑影", "金線", "紅印", "木箱", "燈籠", "石階", "鐵門", "玻璃", "地板", "牆壁",
    "周圍", "周遭", "高興", "高樓", "高亮", "方向", "方法", "方便", "方式", "平安", "平常",
    "黃昏", "黃金", "白天", "白光", "白氣", "白紙", "黑夜", "黑暗", "馬車", "馬上", "火光",
    "花費", "花錢", "水面", "水底", "水位", "風聲", "風吹", "江邊", "河口", "河面", "山頂",
    "山腳", "石頭", "石地", "石碑", "木牌", "木頭", "錢包", "金色", "紅色", "藍色", "綠色",
    "黑色", "白色", "灰色", "青色", "紫色", "黃色", "程中", "路況", "路上", "路口", "路邊",
    "常年", "常識", "古怪", "古老", "古代", "故事", "故鄉", "原來", "原本", "原因", "原則",
    "其實", "其他", "其中", "其餘", "正好", "正常", "正式", "正好", "確實", "的確", "萬一",
    "萬華", "大稻", "北安", "象山", "淡水", "陽明", "台北", "臺北", "台灣", "臺灣", "城隍",
    # Round 11: function words, verb phrases, and truncated profession terms
    "衝到", "建議", "到一個", "他只是", "只有", "鬥職業", "戰鬥職業", "職業", "只是", "只要", "只能", "只好", "只見",
    "來到", "走到", "跑到", "趕到", "拿到", "收到", "看到", "聽到", "找到", "想到", "遇到", "碰到", "撞到",
    # Round 10: common object/role nouns that start with a surname char (e.g. 包裹, 老師)
    "包裹", "包裝", "老師", "老闆", "店長", "隊長", "警察", "醫生", "護士", "司機", "阿姨", "叔叔",
    "伯伯", "大叔", "大哥", "大姊", "小孩", "孩子", "老人", "男人", "女人", "男孩", "女孩",
    "紙箱", "紙袋", "紙條", "紙本", "筆記", "錄音", "鑰匙", "背心", "招牌", "貨品", "物件",
    "工具", "機器", "櫃檯", "書桌", "門把", "窗戶", "樓梯", "走道", "巷口", "街道", "病房",
    "學校", "店裡", "店門", "倉庫", "碼頭", "鐵皮",
}

_CN_NUM = {"零": 0, "一": 1, "二": 2, "兩": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}



# Round 7 fine-grained attribute extractors
_ATTR_CORNER_RE = re.compile(r"([\u4e00-\u9fff]{1,6}?)的?(右下角|右上角|左下角|左上角|背面|內側|外側|正面|紙邊|邊緣|封面|第一頁|第三頁)")
_ATTR_VEHICLE_RE = re.compile(r"([\u4e00-\u9fff]{0,4}(?:深色|黑色|白色|藍色|灰色|紅色|銀色)?(?:廂型車|休旅車|轎車|貨車|卡車|計程車|機車|摩托車))")
_ATTR_QTY_RE = re.compile(r"([\u4e00-\u9fff]{1,6})?(\d+|[一二兩三四五六七八九十百千幾]+)([頁本封次盞天日個顆粒條把隻層])([\u4e00-\u9fff]{0,5})")
_ATTR_TENURE_RE = re.compile(r"(?:上大夜班|做了|上了|待了|待在|在[\u4e00-\u9fff]{1,8}(?:做|上|待))[^，。]{0,8}?(?:已經|整整)?(\d+|[一二兩三四五六七八九十]+)年(?:多|半|左右)?")
_ATTR_WRITING_TOOL_RE = re.compile(r"(原子筆|鉛筆|淡鉛筆字|鋼筆|毛筆|奇異筆|麥克筆|藍筆|紅筆|黑筆|黃色便條紙|便條紙)")
_ATTR_EVENT_DATE_RE = re.compile(
    r"(民國[一二三四五六七八九十百零〇\d]+年(?:[一二三四五六七八九十\d]+月(?:[一二三四五六七八九十\d]+[日號])?)?"
    r"|(?:住院|急診|心電圖|複診|期限|服役|到期|下潛|轉入單人病房|住進單人病房)[^，。；]{0,28})"
)
_ATTR_DISCOVERY_RE = re.compile(r"(?:認出|辨認出|看出|發現|看懂|確認)(?:那是|是|了)?([^，。！？；]{2,26})")

def _parse_num(s: str) -> Optional[int]:
    if not s:
        return None
    s = s.strip()
    if s.isdigit():
        return int(s)
    if s in _CN_NUM:
        return _CN_NUM[s]
    if s.startswith("十") and len(s) == 2 and s[1] in _CN_NUM:
        return 10 + _CN_NUM[s[1]]
    if len(s) == 2 and s[0] in _CN_NUM and s[1] == "十":
        return _CN_NUM[s[0]] * 10
    if len(s) == 3 and s[0] in _CN_NUM and s[1] == "十" and s[2] in _CN_NUM:
        return _CN_NUM[s[0]] * 10 + _CN_NUM[s[2]]
    # Handle 100+ or 2-digit Chinese
    if "百" in s:
        parts = s.split("百", 1)
        h = _CN_NUM.get(parts[0], 1) * 100
        rem = _parse_num(parts[1]) or 0
        return h + rem
    return None


def detect_genre_and_era(title: str, chapters: Sequence[Dict[str, Any]]) -> Tuple[str, str]:
    sample = title + "\n" + "\n".join(
        "\n".join((c.get("paragraphs") or [])[:15]) for c in chapters[:5]
    )
    has_xianxia = bool(re.search(r"煉氣|築基|金丹|元嬰|靈氣|靈石|宗門|丹房|修仙|法寶|修士|長老|功法|靈息", sample))
    has_modern = bool(re.search(r"手機|機車|電梯|病房|醫院|外送|公司|警衛|超商|計程車|網路|LINE|簡訊|電腦|台北|捷運", sample))
    has_game = bool(re.search(r"全服|副本|公會|打王|BOSS|NPC|玩家|伺服器|裝備|技能欄|經驗值|血條|等級|網遊", sample))
    if has_game:
        return "網遊", "game"
    if has_xianxia and has_modern:
        return "都市修仙", "modern"
    if has_xianxia:
        return "純修仙", "ancient"
    if has_modern:
        return "都市", "modern"
    return "unknown", "unknown"


# --- Regex patterns ---
_NAME_CTX_RE = re.compile(
    r"([\u4e00-\u9fff]{2,3})(?=(?:是|在|說|問|笑|嘆|點頭|搖頭|走|站|坐|看|盯|伸手|抬頭|回頭|轉身|低聲|輕聲|冷聲|沉默|接過|遞給|掏出|拿出|把|對|跟|和|的(?:手|眼|臉|聲音|手機|背影|衣服|肩膀|手臂|左|右)))"
)
_ALIAS_RE = re.compile(r"([\u4e00-\u9fff]{2,3})[^。\n]{0,8}(?:外號|綽號|人稱|又叫|別稱)[「『]?([\u4e00-\u9fff]{2,5})[」』]?")
_KINSHIP_RE = re.compile(
    r"([\u4e00-\u9fff]{2,3})(?:是|叫|喊|稱)[^，。\n]{0,4}(?:我|他|她|([\u4e00-\u9fff]{2,3}))的?(哥哥|弟弟|姊姊|姐姐|妹妹|父親|爸爸|母親|媽媽|師父|師兄|師姐|師弟|師妹|叔叔|阿姨|表哥|表妹|爺爺|奶奶|丈夫|妻子)"
)
_DEATH_RE = re.compile(
    r"([\u4e00-\u9fff]{2,3})[^，。！？；：\n]{0,6}(?:已經死了|死了|身亡|氣絕|斷氣|喪命|咽了氣|嚥了氣|死在了|成了屍體|被殺死了|倒在血泊中沒了氣息)"
)
_INJURY_RE = re.compile(
    r"([\u4e00-\u9fff]{2,3})的?((?:左|右)?(?:手臂|手腕|手指|膝蓋|胸口|肋骨|手|臂|肩|腿|腳|指|眼))[^，。！？；：\n]{0,6}(?:斷了|折了|骨折|廢了|重傷|被斬斷|被刺穿|脫臼|瘸了|瞎了|劃出一道深口|血流不止)"
)
_HEAL_RE = re.compile(
    r"([\u4e00-\u9fff]{2,3})[^，。！？；：\n]{0,12}(?:傷好了|痊癒|癒合|接好了|恢復如初|康復|包紮好|止住血)"
)
_APPEAR_RE = re.compile(
    r"([\u4e00-\u9fff]{2,3})[^，。！？；：\n]{0,10}((?:左|右)(?:眼|臉|頰|手|手腕|臂|耳|眉|肩))[^，。！？；：\n]{0,8}(疤|傷疤|胎記|痣|紋身|刺青|缺|斷|瞎|戴著)"
)
_LOC_RE = re.compile(
    r"([\u4e00-\u9fff]{2,3})(?:來到|抵達|趕到|走進|停在|坐在|留在|人在)([\u4e00-\u9fff]{2,8}(?:醫院|病房|大樓|巷子|河口|堤防|小吃部|辦公室|丹房|伙房|鬼市|老街|廟|站|樓|室|堂|山|村|鎮|城|府|殿|閣|店))"
)

# Item actions
_ITEM_NOUN = r"([\u4e00-\u9fff]{2,6}?(?:刀|劍|槍|弓|符|丹|藥|丸|散|瓶|壺|盒|箱|袋|紙|信|書|簿|冊|圖|印|牌|令|令牌|錶|表|戒|戒指|鐲|玉|佩|珠|鏡|燈|燈籠|傘|扇|杖|棍|鎖|鑰匙|手機|證物袋|保溫箱|護身符|靈石|令牌|手錶|項鍊|匕首|鐵鍊|火摺子|羅盤))"
_ITEM_ACQ_RE = re.compile(
    rf"(?:得到|拿到|撿到|買了|收下|獲得|領到|遞給[^。\n]{{0,4}}|交給[^。\n]{{0,4}}|送給[^。\n]{{0,4}}|找到|摸出)[^。\n]{{0,8}}?(?:([一二兩三四五六七八九十\d]+)(?:把|柄|支|張|顆|粒|瓶|個|隻|塊|面|盞|封|本|條|件|枚))?[^。\n]{{0,6}}?{_ITEM_NOUN}"
)
_ITEM_USE_RE = re.compile(
    rf"(?:掏出|拿出|舉起|揮舞|亮出|打開|戴上|穿上|使用|催動|服下|喝下|吃下|點燃|握緊|抽出|拔出)[^。\n]{{0,8}}?(?:那(?:把|柄|支|張|顆|粒|瓶|個|隻|塊|面|盞|封|本|條|件|枚)|([一二兩三四五六七八九十\d]+)(?:把|柄|支|張|顆|粒|瓶|個|隻|塊|面|盞|封|本|條|件|枚))?[^。\n]{{0,6}}?{_ITEM_NOUN}"
)
_ITEM_LOSS_RE = re.compile(
    rf"{_ITEM_NOUN}[^，。！？；：\n]{{0,16}}(?:用完了|用光了|耗盡了|喝光了|吃光了|燒毀了|燒成灰|碎了|摔碎|砸碎|斷成兩截|徹底毀了|毀了|丟了|遺失|弄丟|被搶走|被奪走|交出去了|送人了|賣掉了|沉入河底|化為飛灰)"
)
_ITEM_LOSS_PREFIX_RE = re.compile(
    rf"(?:用完|用光|耗盡|喝光|吃光|燒毀|摔碎|砸碎|弄丟|遺失|丟掉|扔掉|毀掉|交出|送走|賣掉)了?[^，。！？；：\n]{{0,8}}?{_ITEM_NOUN}"
)
_ITEM_COUNT_RE = re.compile(
    rf"(?:剩下|還有|共有|一共|只剩|手裡有|兜裡有|帶著)[^。\n]{{0,6}}?([一二兩三四五六七八九十\d]+)(?:把|柄|支|張|顆|粒|瓶|個|隻|塊|面|盞|封|本|條|件|枚)[^。\n]{{0,4}}?{_ITEM_NOUN}"
)
_ITEM_COLOR_PROP_RE = re.compile(
    rf"(暗紅|深藍|墨綠|淺灰|淡黃|生鏽|破舊|全新|透明|紅|藍|青|黑|白|灰|紫|黃|金|銀|銅|鐵|木|玉)色?的?{_ITEM_NOUN}"
)

# Cultivation / game levels / stats / currency
_CULT_LEVELS = {
    "煉氣": 100, "築基": 200, "金丹": 300, "元嬰": 400, "化神": 500, "合體": 600, "渡劫": 700, "大乘": 800,
}
_SUB_LEVELS = {"初期": 1, "一": 1, "二": 2, "三": 3, "中期": 4, "四": 4, "五": 5, "六": 6, "後期": 7, "七": 7, "八": 8, "九": 9, "圓滿": 10, "大圓滿": 10}
_CULT_RE = re.compile(r"(煉氣|築基|金丹|元嬰|化神|合體|渡劫|大乘)([一二三四五六七八九\d]+層|初期|中期|後期|大?圓滿)")
_GAME_LV_RE = re.compile(r"(?:自身|目前|現在|已經|升到|達到|才|只有|【[^】]{0,6})(?:Lv\.?|LV\.?|等級[：:\s]*)(\d+)|(?:他|她|我|主角)[^，。\n]{0,6}(?:升到|達到|才|只有)(\d+)\s*級")
_STAT_RE = re.compile(r"【(?:累計)?(靈息|靈力|法力|貢獻點|金幣|銀兩|餘額|HP|MP)[：:]\s*(\d+)】")
_MONEY_RE = re.compile(r"(?:手上|身上|口袋裡|餘額|共有|只剩)[^。\n]{0,6}?([一二兩三四五六七八九十百千萬\d]+)\s*(元|塊靈石|靈石|金幣|銀兩)")

# Location distance & travel time
_DIST_RE = re.compile(
    r"(?:^|從|自|[，。！？；：\s]|說|道|看)([\u4e00-\u9fff]{2,6}?)到([\u4e00-\u9fff]{2,5}?)(?:[，。！？；：\s]|足足有|共有|大約|大概|約|有|要|只要|需要|騎車|開車|步行|走路|搭車|騎馬|飛){1,3}([一二兩三四五六七八九十\d]+(?:\.\d+)?)\s*(公里|里|公尺|步|小時|個小時|分鐘|時辰|天)"
)

# World rules & foreshadowing
_RULE_RE = re.compile(r"(?:規矩|規定|法則|鐵律|禁令|禁忌|冷卻|上限|條例|規則|嚴禁|禁止|不得[^。！？\n]{2,14}|不能超過|只要[^，。！？\n]{2,18}就(?:會|能|得|是)|只有[^，。！？\n]{2,14}才能)")
_FORESHADOW_RE = re.compile(r"(?:答應|約定|發誓|總有一天|以後一定|下次再|欠你一個|留個記號)")


def _clean_item_name(raw: str) -> str:
    raw = re.sub(r"^(?:那|這|一|兩|三|四|五|六|七|八|九|十|\d+)(?:把|柄|支|張|顆|粒|瓶|個|隻|塊|面|盞|封|本|條|件|枚)?", "", raw)
    raw = re.sub(r"^[\u4e00-\u9fff]{1,3}的", "", raw)
    raw = re.sub(r"^(?:的|了|著|個|隻)", "", raw).strip()
    return raw


_NON_NAME_PREFIXES = (
    "公文", "計時", "系統", "任務", "訂單", "資料", "檔案", "紀錄", "記錄", "名單",
    "巡邏", "保溫", "信封", "通知", "公告", "規矩", "規則", "條例", "時間", "日期",
    "地點", "位置", "方向", "距離", "溫度", "聲音", "畫面", "螢幕", "手機", "電話",
    "電腦", "網路", "密碼", "帳號", "鑰匙", "鐵門", "木門", "石階", "台階", "騎樓",
    "巷口", "路口", "街道", "走廊", "迴廊", "水路", "入口", "出口", "背包", "外套",
    "封面", "書皮", "票根", "箭頭", "木牌", "燈罩", "紅紙", "火光", "白霧", "黑影",
)

_NON_NAME_TAIL_FUNC = set(
    "還也又再就才卻都已沒不要會能可正剛先便則並將把被讓給對跟向從往在到裡外上下前後中間邊旁側處時候內"
)


def _is_valid_char_name(name: str) -> bool:
    if len(name) < 2 or len(name) > 3:
        return False
    if name in _CHAR_STOP:
        return False
    if name.startswith(_NON_NAME_PREFIXES):
        return False
    if name[0] not in _SURNAMES and not name.startswith(("小", "老", "阿")):
        return False
    if any(c in "的了是在有和與把被讓給說看走站坐這那什怎一二三四五六七八九十只到從用衝建職議鬥" for c in name):
        return False
    if name[0] in "他她它牠我你您這那每某另各其所":
        return False
    if len(name) == 3 and name[-1] in _NON_NAME_TAIL_FUNC:
        return False
    if name[-1] in "器機計表儀燈箱簿單紙牌線門窗車船魚竿鉤網廳房室樓街巷店站院所局庭署令印符丹藥茶酒飯麵湯肉菜筆尺鐘鎖鑰繩袋包盒瓶碗杯盤鍋勺刀劍槍戟盾甲衣褲鞋帽巾帶鏡床桌椅櫃架板牆磚石木鐵銅金銀水火風雨雪霧光影聲味氣":
        return False
    return True


def _extract_cult_val(realm: str, sub: str) -> int:
    base = _CULT_LEVELS.get(realm, 0)
    sub_clean = sub.replace("層", "")
    if sub_clean.isdigit():
        return base + int(sub_clean)
    return base + _SUB_LEVELS.get(sub_clean, 0)



# --- Round 13: Fixed traits (locations/items/diagrams), cognition timeline, event date ledger ---
_MODIFIER_PREFIX_RE = re.compile(
    r"^(?:那|這|每|某|另|其餘|原有|原本|手上|手裡|桌邊|桌上|牆上|門上|裡面|外面)?"
    r"(?:一|兩|二|三|四|五|六|七|八|九|十|\d+)?(?:本|個|隻|條|把|張|塊|封|座|間|處|扇|面|盞|件|套|副|雙)?"
    r"(?:深|淺|暗|淡|亮|老|舊|新|大|小|長|短|寬|窄|厚|薄|破|破舊|泛黃|焦邊|全新)?"
    r"(?:紅|藍|綠|黃|黑|白|灰|紫|青|金|銀|銅|鐵|棕|褐|橙|粉)?(?:色)?的?"
)


_ENTITY_DEMONSTRATIVE_RE = re.compile(
    r"^(?:那|這|該|原本的?|原來的?|那扇|這扇|那道|這道|那把|這把|那張|這張|那隻|這隻|那個|這個|那根|這根|那條|這條|那座|這座|那間|這間|那棟|這棟)+"
)
_DISAMBIG_TYPE_SUFFIXES = (
    "渡口", "上游", "下游", "後門", "前門", "大門", "側門", "鐵門", "木門", "玻璃門",
    "縣", "鎮", "村", "鄉", "幫", "派", "門", "閣", "樓", "店", "坊", "巷", "街", "橋", "廟", "院", "館", "堂", "府", "港", "站", "窗",
)


def _canonical_entity_name(raw: str) -> str:
    s = (raw or "").strip()
    if not s:
        return ""
    s = _ENTITY_DEMONSTRATIVE_RE.sub("", s).strip()
    # Strip leading material/color modifier only if it does NOT destroy a disambiguating place/org suffix
    s2 = _MODIFIER_PREFIX_RE.sub("", s).strip()
    # Remove possessive 「的」 inside compound entity names like 「烘焙坊的後門」 -> 「烘焙坊後門」
    s2 = re.sub(r"([\u4e00-\u9fff]{2,5})的(後門|前門|大門|側門|門口|窗戶|鑰匙|招牌|屋頂|地板|牆面|圍牆|櫃檯|桌子)", r"\1\2", s2)
    return s2 if len(s2) >= 2 else s


def _register_entity_alias(ledger: StoryLedger, canonical: str, raw: str) -> None:
    if not canonical or not raw:
        return
    aliases = ledger.entity_aliases.setdefault(canonical, [])
    if raw not in aliases:
        aliases.append(raw)


_V14_PLACE_LEAD_VERB_RE = re.compile(r"^[\u4e00-\u9fff]{0,3}?(?:推開|拉開|關上|打開|走進|走出|來到|回到|望著|看著|盯著|走向|經過|穿過|離開|站在|坐在|停在|回到|從|在|到|進|出)")
_V14_COMPOUND_MAT_NOUN_RE = re.compile(
    r"(?:([\u4e00-\u9fff]{2,6}?(?:坊|店|館|院|樓|屋|房|寺|廟|廳|室|倉|庫|宅|府|巷|街|橋))的?)?"
    r"(?:那扇|這扇|那道|這道|那把|這把|那張|這張|那座|這座|那只|這只|那個|這個)?"
    r"(木質|木頭|木板|木製|木|玻璃|鐵製|鐵皮|鐵|黃銅|銅製|銅|銀色|銀製|銀|金色|金製|塑膠皮|塑膠|布面|帆布|牛皮|皮革|石頭|石板|石製|石|水泥|陶瓷|紙板|紙質|不鏽鋼|竹製|竹)的?"
    r"(後門|前門|大門|側門|木門|門|窗戶|窗|鑰匙|箱子|盒子|桌子|椅子|橋|欄杆|圍牆|招牌|牌子|燈籠|燈罩|櫃檯|地板|屋頂|牆面|名牌|令牌|護身符)"
)
_V14_PREDICATE_MAT_RE = re.compile(
    r"([\u4e00-\u9fff]{2,6}?(?:後門|前門|大門|側門|大廳|門口|窗戶|鑰匙|招牌|名牌|木牌|箱子|保溫箱|巡邏簿|筆記本|燈罩|燈籠|屋頂|地板|櫃檯|桌子|圍牆|橋))"
    r"(?:原本|本來|一直|其實|向來|明明)?(?:是|為|改成|換成|變成|用|由|採用)"
    r"(?:一扇|一道|一把|一張|一塊|一座|一個)?(?:厚重的?|老舊的?|斑駁的?|透明的?|磨砂的?|冰冷的?|沉重的?|漆黑的?|暗紅的?)?"
    r"(木頭|木質|木板|木製|木|玻璃|鐵製|鐵皮|鐵|黃銅|銅製|銅|銀色|銀製|銀|金色|金|塑膠皮|塑膠|布面|帆布|牛皮|皮革|石頭|石板|石製|石|水泥|陶瓷|紙質|紙板|不鏽鋼|竹製|竹)(?:做的|製的|造的|打造|材質|門|窗|的)?"
)
_V14_LEFT_RIGHT_RE = re.compile(
    r"(左|右)(手|臂|肩|耳|眼|臉|頰|眉|腿|腳|膝|掌|腕|指)(?:掌心|背|側|邊|上|裡|中)?[^，。！？；\n]{0,10}(胎記|疤痕|傷疤|刀疤|缺指|斷指|少了一根指頭|刺青|紋身|耳環|耳釘|黑痣|紅痣|痣|失明|瞎了|瘸了)"
)
_V14_COUNT_LIMIT_RE = re.compile(
    r"([\u4e00-\u9fff]{2,6}?)(?:最多|至多|上限(?:是|為)?|一共只有|總共只有|只有|共有|限)(?:能容納|能放|能坐|能進)?([0-9一二兩三四五六七八九十百]+)(?:個|名|人|把|扇|張|隻|件|枚|條|次|間|層|把鑰匙|扇門)"
)
_V14_STATE_CHANGE_RE = re.compile(
    r"([\u4e00-\u9fff]{2,8}?(?:後門|前門|大門|側門|門|窗戶|窗|鑰匙|招牌|木牌|箱子|保溫箱|巡邏簿|筆記本|燈罩|燈籠|屋頂|地板|櫃檯|桌子|圍牆|橋|房子|店面|烘焙坊))"
    r"[^，。！？；\n]{0,14}(燒毀|燒掉|失火|被火燒|重建|重修|改建|翻修|換成|更換|改換|重漆|重新粉刷|重做|打破|砸碎|碎裂|拆掉|拆毀|替換|重新打造)"
)


def _normalize_material_value(val: str) -> str:
    v = (val or "").strip()
    mapping = [
        (("木質", "木頭", "木板", "木製", "木"), "木"),
        (("玻璃",), "玻璃"),
        (("不鏽鋼", "鐵製", "鐵皮", "鐵"), "鐵"),
        (("黃銅", "銅製", "銅"), "銅"),
        (("銀色", "銀製", "銀"), "銀"),
        (("金色", "金製", "金"), "金"),
        (("塑膠皮", "塑膠"), "塑膠"),
        (("布面", "布料", "帆布"), "布"),
        (("牛皮", "皮革", "皮面", "皮質"), "皮"),
        (("石頭", "石板", "石磚", "石製", "石"), "石"),
        (("水泥",), "水泥"),
        (("陶瓷",), "陶瓷"),
        (("紙質", "紙板", "牛皮紙"), "紙"),
        (("竹製", "竹"), "竹"),
    ]
    for keys, norm in mapping:
        if any(k in v for k in keys):
            return norm
    return v


_R13_LOC_NOUN_RE = re.compile(
    r"([一-鿿]{0,4}(?:迴廊|走廊|走道|巷子|巷口|街道|窄水路|水路|通道|石邊|台階|騎樓|樓梯|大廳|前廳|後廳|房間|客房|病房|辦公室|倉庫|碼頭|戲院|廟|橋|堤防|入口|出口|門口|窗邊))"
)
_R13_WIDTH_CAP_RE = re.compile(
    r"(?:不寬|很窄|極窄|寬敞|狹窄|狹長|(?:兩|三|四|一|幾)個?人(?:並肩|同時)?(?:勉強)?(?:能過|通行|走)|一次只能[一兩二三]個?人(?:走|通過|過)|(?:寬|長|高|厚|深|直徑)(?:約|大概|大約|不到|超過|足足)?[0-9一二兩三四五六七八九十百]+(?:\.[0-9]+)?(?:公尺|公分|米|厘米|尺|寸|步|個手掌))"
)
_R13_MATERIAL_RE = re.compile(
    r"((?:藍色|紅色|黑色|白色|灰色|深色|淺色|黃色|綠色|暗紅|深藍)?(?:塑膠皮|塑膠|布面|布料|帆布|牛皮|皮革|皮面|皮質|木質|木頭|木板|鐵皮|鐵製|銅製|黃銅|金屬|不鏽鋼|紙質|紙板|牛皮紙|玻璃|陶瓷|石頭|石板|石磚|水泥)(?:封面|書皮|外殼|表面|材質|地板|地面|牆面)?)(?![袋繩圍籬管門窗車橋椅桌])"
)
_R13_ITEM_NOUN_RE = re.compile(
    r"((?:藍色|紅色|黑色|白色|灰色|深色|淺色|黃色|綠色|舊|新)?(?:巡邏簿|簿子|筆記本|日記本|日誌|保溫箱|木箱|箱子|背包|書包|外套|衣服|信封|催單函|票根|木牌|燈罩|燈籠|名牌|招牌|鑰匙|手機|證物袋|紙袋|紙箱|名冊|名單|手冊|護身符|令牌|羅盤|釣竿|魚線|銅勺|鍋子))"
)
_R13_DIAGRAM_PART_RE = re.compile(
    r"((?:箭頭|符號|標記|圖形|線條|紅線|黑線|虛線|實線)[^。！？\n]{0,48}(?:尖端|筆尖|尾端|起點|終點|箭尾|箭身)[^。！？\n]{0,14}|(?:箭頭|符號|標記|圖形|線條|紅線|黑線|虛線|實線)[^。！？\n]{0,16}(?:指向|朝向)[^。！？\n]{0,12})"
)
_R13_COG_REVISED_RE = re.compile(
    r"(?:以前|原本|本來|起初|一開始)[^。！？\n]{0,10}(?:一直以為|以為|還以為)[^。！？\n]{2,36}(?:後來|才|結果|其實|沒想到)(?:發現|知道|明白|懂|原來)"
)
_R13_COG_LEARNED_RE = re.compile(
    r"(?:得知|發現|才知道|這才知道|才明白|明白|意識到|親口(?:告訴|說)|回答(?:說)?[：:「]|(?:原來|其實)[^。！？\n]{1,18}(?:早就|可以走了|在等人|不是|就是|是指))"
)
_R13_COG_BELIEVED_RE = re.compile(
    r"(?:一直以為|還以為|早就知道|早該知道)"
)
_R13_SCENE_DATE_RE = re.compile(
    r"([0-9一二三四五六七八九十]+月(?:初[一二三四五六七八九十]|[0-9一二三四五六七八九十廿]+[日號]))"
    r"(?:星期[一二三四五六日天])?"
    r"(?:[，、\s]*(?:早上|清晨|上午|中午|下午|傍晚|黃昏|晚上|夜裡|深夜|凌晨))?"
)
_R13_EVENT_CUE_RE = re.compile(
    r"(?:落在|多了一封|一封信|第一封|第二封|第三封|催單函|最終訂單|出現|收到|寄到|寄來|貼上|到期|截止|期限|動工|開工|失火|火災|停電|住院|坐下|坐在|停在|開始|結束|完成|離開|簽名|簽下|拿到|撿到)"
)
_R13_PAST_EVENT_ATTR_RE = re.compile(
    r"(?:那是|這是|是在|屬於|落在|來自|寄自|寄來|寫於|發生在|出現於|出現在|始於|起於)\s*$"
)


def _extract_r13_chapter_facts(ledger: StoryLedger, seq: int, paras: Sequence[str], active_chars: Sequence[str], counts: Counter) -> None:
    # Track chapter scene date (ignoring recalled past dates like 「那是三月三日…」)
    ch_scene_date = ""
    for pi, p in enumerate(paras, 1):
        no_q = re.sub(r"「[^」]*」|『[^』]*』", "", p)
        if not no_q.strip():
            continue
        for m in _R13_SCENE_DATE_RE.finditer(no_q):
            before = no_q[:m.start()]
            if _R13_PAST_EVENT_ATTR_RE.search(before):
                continue
            if re.search(r"(?:離|距離|距|預計|預定|將於|定於|訂於|回憶|想起|記得)\s*$", before):
                continue
            is_open = pi <= 2 and m.start() <= 10
            has_tod = bool(re.search(r"(?:早上|清晨|上午|中午|下午|傍晚|黃昏|晚上|夜裡|深夜|凌晨)", m.group(0)))
            if is_open or (m.start() <= 6 and has_tod):
                ch_scene_date = m.group(0).strip()
                break
        if ch_scene_date:
            break

    # Deduplicate per-chapter fixed traits
    seen_traits = set()
    for pi, p in enumerate(paras, 1):
        quote = p[:160]
        # 1. Fixed traits: location width/capacity/dimension/material
        loc_hits = [m.group(1).strip() for m in _R13_LOC_NOUN_RE.finditer(p) if len(m.group(1).strip()) >= 2]
        wc_m = _R13_WIDTH_CAP_RE.search(p)
        if loc_hits and wc_m:
            loc = loc_hits[0]
            canon = _canonical_entity_name(loc)
            val = wc_m.group(0)
            key = (canon, "width_capacity", val)
            if key not in seen_traits:
                seen_traits.add(key)
                ledger.fixed_traits.append({
                    "entity": loc, "canonical": canon, "kind": "location",
                    "trait_type": "width_capacity", "value": val,
                    "chapter": seq, "paragraph": pi, "quote": quote,
                })
                counts["fixed_traits"] += 1
        # Fixed traits: item/location material / color / cover (same sentence only)
        for _sent in re.split(r"(?<=[。！？])", p):
            if not _sent.strip():
                continue
            mat_m = _R13_MATERIAL_RE.search(_sent)
            if not mat_m:
                continue
            s_items = [m.group(1).strip() for m in _R13_ITEM_NOUN_RE.finditer(_sent) if len(m.group(1).strip()) >= 2]
            s_locs = [m.group(1).strip() for m in _R13_LOC_NOUN_RE.finditer(_sent) if len(m.group(1).strip()) >= 2]
            if not (s_items or s_locs):
                continue
            ent = s_items[0] if s_items else s_locs[0]
            kind = "item" if s_items else "location"
            canon = _canonical_entity_name(ent)
            val = mat_m.group(1)
            key = (canon, "material", val)
            if key not in seen_traits:
                seen_traits.add(key)
                ledger.fixed_traits.append({
                    "entity": ent, "canonical": canon, "kind": kind,
                    "trait_type": "material", "value": val,
                    "chapter": seq, "paragraph": pi, "quote": quote,
                })
                counts["fixed_traits"] += 1
        # V14 fixed traits: compound material+structure nouns (e.g. 烘焙坊那扇玻璃後門, 黃銅鑰匙)
        for _cm in _V14_COMPOUND_MAT_NOUN_RE.finditer(p):
            _place_pfx = _V14_PLACE_LEAD_VERB_RE.sub("", (_cm.group(1) or "").strip()).strip()
            _mat_raw = (_cm.group(2) or "").strip()
            _noun = (_cm.group(3) or "").strip()
            if not _mat_raw or not _noun:
                continue
            # Avoid false matches like 「木門」 being matched as mat=木 noun=木門 -> normalize noun to 門
            if _noun == "木門":
                _noun = "門"
            # Try to inherit nearby place prefix in same clause if not directly attached
            if not _place_pfx:
                _cstart = max(p.rfind("，", 0, _cm.start()), p.rfind("。", 0, _cm.start()), 0)
                _pm = re.search(r"([\u4e00-\u9fff]{2,5}(?:坊|店|館|院|樓|屋|房|寺|廟|廳|室|倉|庫|宅|府))", p[_cstart:_cm.start()])
                if _pm:
                    _place_pfx = _pm.group(1)
            _raw_ent = f"{_place_pfx}{_noun}" if _place_pfx else _noun
            _canon = _canonical_entity_name(_raw_ent)
            _norm_mat = _normalize_material_value(_mat_raw)
            _register_entity_alias(ledger, _canon, _cm.group(0))
            _key = (_canon, "material", _norm_mat)
            if len(_canon) >= 2 and _key not in seen_traits:
                seen_traits.add(_key)
                ledger.fixed_traits.append({
                    "entity": _raw_ent, "canonical": _canon, "kind": "structure_or_item",
                    "trait_type": "material", "value": _norm_mat, "raw_value": _mat_raw,
                    "chapter": seq, "paragraph": pi, "quote": quote,
                })
                counts["fixed_traits"] += 1

        # V14 fixed traits: predicate material statements (e.g. 烘焙坊的後門是木門 / 鑰匙是黃銅的)
        for _pm2 in _V14_PREDICATE_MAT_RE.finditer(p):
            _raw_ent = (_pm2.group(1) or "").strip()
            _mat_raw = (_pm2.group(2) or "").strip()
            _canon = _canonical_entity_name(_raw_ent)
            _norm_mat = _normalize_material_value(_mat_raw)
            _register_entity_alias(ledger, _canon, _raw_ent)
            _key = (_canon, "material", _norm_mat)
            if len(_canon) >= 2 and _key not in seen_traits:
                seen_traits.add(_key)
                ledger.fixed_traits.append({
                    "entity": _raw_ent, "canonical": _canon, "kind": "structure_or_item",
                    "trait_type": "material", "value": _norm_mat, "raw_value": _mat_raw,
                    "chapter": seq, "paragraph": pi, "quote": quote,
                })
                counts["fixed_traits"] += 1

        # V14 fixed traits: character left/right permanent features (scar, birthmark, missing finger, etc.)
        for _lr in _V14_LEFT_RIGHT_RE.finditer(p):
            _side, _part, _feat = _lr.group(1), _lr.group(2), _lr.group(3)
            _s_start = max(p.rfind("。", 0, _lr.start()), p.rfind("！", 0, _lr.start()), p.rfind("？", 0, _lr.start())) + 1
            _s_pre = p[_s_start:_lr.start()]
            _pool = list(dict.fromkeys(list(active_chars) + list(ledger.characters.keys())))
            _ch_nm = ""
            _hits = [(_s_pre.rfind(cn), cn) for cn in _pool if cn in _s_pre]
            if _hits:
                _hits.sort(key=lambda x: (-x[0], -len(x[1])))
                _ch_nm = _hits[0][1]
            else:
                _nm = re.match(r"\s*([\u4e00-\u9fff]{2,3})(?:抬起|伸出|舉起|露出|低頭|看著|摸著|撫著|的|在|左|右)", _s_pre)
                if _nm and _is_valid_char_name(_nm.group(1)):
                    _ch_nm = _nm.group(1)
            if not _ch_nm:
                continue
            _canon = f"{_ch_nm}:{_part}:{_feat}"
            _key = (_canon, "left_right", _side)
            if _key not in seen_traits:
                seen_traits.add(_key)
                ledger.fixed_traits.append({
                    "entity": _ch_nm, "canonical": _canon, "kind": "character",
                    "trait_type": "left_right", "value": f"{_side}{_part}{_feat}",
                    "side": _side, "chapter": seq, "paragraph": pi, "quote": quote,
                })
                counts["fixed_traits"] += 1

        # V14 fixed traits: count limits / capacities
        for _cl in _V14_COUNT_LIMIT_RE.finditer(p):
            _raw_ent = _cl.group(1).strip()
            _num_v = _parse_num(_cl.group(2))
            if _num_v is None or len(_raw_ent) < 2:
                continue
            _canon = _canonical_entity_name(_raw_ent)
            _key = (_canon, "count_limit", str(_num_v))
            if _key not in seen_traits:
                seen_traits.add(_key)
                ledger.fixed_traits.append({
                    "entity": _raw_ent, "canonical": _canon, "kind": "rule",
                    "trait_type": "count_limit", "value": str(_num_v), "raw_value": _cl.group(2),
                    "chapter": seq, "paragraph": pi, "quote": quote,
                })
                counts["fixed_traits"] += 1

        # V14 state-changing events (burn/rebuild/replace/repaint -> cancels fixed-attribute conflict across event)
        for _sc in _V14_STATE_CHANGE_RE.finditer(p):
            _raw_ent = re.sub(r"^[\u4e00-\u9fff]{0,4}?(?:把|將|讓|令|使|連|將那|把那)", "", _sc.group(1).strip()).strip()
            _verb = _sc.group(2).strip()
            _canon = _canonical_entity_name(_raw_ent)
            if len(_canon) >= 2:
                ledger.state_changes.append({
                    "entity": _raw_ent, "canonical": _canon, "verb": _verb,
                    "chapter": seq, "paragraph": pi, "quote": quote,
                })

        # Fixed traits: diagram / mark part names (e.g. 箭頭 + 尖端 / 筆尖)
        dm = _R13_DIAGRAM_PART_RE.search(p)
        if dm:
            val = dm.group(1).strip()
            ent_m = re.match(r"(箭頭|符號|標記|圖形|線條|紅線|黑線|虛線|實線)", val)
            ent = ent_m.group(1) if ent_m else "圖形"
            key = (ent, "diagram_part", val[:20])
            if key not in seen_traits:
                seen_traits.add(key)
                ledger.fixed_traits.append({
                    "entity": ent, "canonical": ent, "kind": "diagram",
                    "trait_type": "diagram_part", "value": val[:40],
                    "chapter": seq, "paragraph": pi, "quote": quote,
                })
                counts["fixed_traits"] += 1

        # 2. Cognition change timeline
        cog_kind = ""
        if _R13_COG_REVISED_RE.search(p):
            cog_kind = "revised"
        elif _R13_COG_LEARNED_RE.search(p):
            cog_kind = "learned"
        elif _R13_COG_BELIEVED_RE.search(p):
            cog_kind = "believed"
        if cog_kind:
            actor = next((cn for cn in active_chars if cn in p), "")
            if not actor:
                actor = next((cn for cn in ledger.characters if cn in p), "角色")
            # Extract compact topic terms (2-4 char Hanzi words excluding common function words)
            clean_p = re.sub(r"[^\u4e00-\u9fff]", " ", p)
            t_terms = []
            for seg in clean_p.split():
                if 2 <= len(seg) <= 4 and seg not in _CHAR_STOP:
                    t_terms.append(seg)
                elif len(seg) > 4:
                    for k in range(0, min(len(seg) - 1, 8), 2):
                        bg = seg[k:k+2]
                        if bg not in _CHAR_STOP:
                            t_terms.append(bg)
            ledger.cognition_events.append({
                "character": actor,
                "kind": cog_kind,
                "topic_terms": list(dict.fromkeys(t_terms))[:10],
                "chapter": seq,
                "paragraph": pi,
                "quote": quote,
            })
            counts["cognition_events"] += 1

        # 3. Event date ledger (separate occurred / started / due / ended)
        if _R13_EVENT_CUE_RE.search(p):
            # Determine phase
            if re.search(r"到期|截止|期限|最後期限", p):
                phase = "due"
            elif re.search(r"動工|開工|開始|啟程|開服", p):
                phase = "started"
            elif re.search(r"結束|完成|關閉|結案", p):
                phase = "ended"
            else:
                phase = "occurred"
            # Explicit date in paragraph or chapter scene date
            exp_m = _R13_SCENE_DATE_RE.search(p)
            ev_date = exp_m.group(0).strip() if exp_m else ch_scene_date
            if ev_date:
                # Skip if paragraph is merely recalling a past event with 「那是...」
                is_recalled = bool(re.search(r"(?:那是|這是)[^。！？]{0,20}(?:落在|出現|寄來|收到|發生|留下)", p))
                if not is_recalled:
                    ev_label = p[:48].strip()
                    ledger.event_dates.append({
                        "event": ev_label,
                        "phase": phase,
                        "date_str": ev_date,
                        "chapter": seq,
                        "paragraph": pi,
                        "quote": quote,
                    })
                    counts["event_dates"] += 1


def extract_chapter(ledger: StoryLedger, chapter: Dict[str, Any]) -> Dict[str, int]:
    """Incrementally extract story-state facts from one chapter into ledger."""
    seq = int(chapter.get("seq", chapter.get("display_position", 0)))
    if seq in ledger.chapters_indexed:
        return {"skipped": 1}

    paras = chapter.get("paragraphs") or []
    counts = Counter()

    # Pass 1: find candidate character names in this chapter
    local_names: Counter = Counter()
    for p in paras:
        for m in _NAME_CTX_RE.finditer(p):
            cand = m.group(1)
            if _is_valid_char_name(cand):
                local_names[cand] += 1
        # Also match already known characters
        for kn in ledger.characters:
            if kn in p:
                local_names[kn] += p.count(kn)

    # Round 10: filter out 3-char tokens formed by <known 2-char name> + verb/body/function char (e.g. 韓冬點)
    _TRAIL_VERB_OR_FUNC = set("點搖笑哭喊問答拿握提放推拉開關進出回轉低抬伸縮靠停跑跳倒想聽聞摸拍敲打寫畫翻收遞接借還送等望盯愣嘆吸吐喝吃穿脫頭手腳眼身心口臉眉背肩也又再卻就才只還已沒不要會能可正剛先便則並將把被讓給對跟向從往在到")
    known_2 = {n for n in ledger.characters if len(n) == 2} | {n for n, c in local_names.items() if len(n) == 2 and c >= 2}
    active_chars = [
        n for n, c in local_names.items()
        if (c >= 2 or n in ledger.characters)
        and not (len(n) == 3 and n[:2] in known_2 and n[2] in _TRAIL_VERB_OR_FUNC)
    ]
    for pi, p in enumerate(paras, 1):
        quote = p[:80]
        # Track mentions & first/last seen
        for ch_name in active_chars:
            if ch_name in p:
                cs = ledger.characters.get(ch_name)
                if cs is None:
                    cs = CharacterState(name=ch_name, first_seen={"chapter": seq, "paragraph": pi})
                    ledger.characters[ch_name] = cs
                    counts["new_chars"] += 1
                cs.mentions += 1
                cs.last_seen = {"chapter": seq, "paragraph": pi}

        # Aliases
        for m in _ALIAS_RE.finditer(p):
            cname, alias = m.group(1), m.group(2)
            if cname in ledger.characters and alias not in ledger.characters[cname].aliases:
                ledger.characters[cname].aliases.append(alias)

        # Kinship
        for m in _KINSHIP_RE.finditer(p):
            subj, target, rel = m.group(1), m.group(2) or "主角", m.group(3)
            if _is_valid_char_name(subj):
                cs = ledger.characters.setdefault(subj, CharacterState(name=subj, first_seen={"chapter": seq, "paragraph": pi}))
                cs.kinship.setdefault(target, {"relation": rel, "chapter": seq, "paragraph": pi, "quote": quote})

        # Death
        death_found = False
        for m in _DEATH_RE.finditer(p):
            cname = m.group(1)
            if _is_valid_char_name(cname) or cname in ledger.characters:
                death_found = True
                cs = ledger.characters.setdefault(cname, CharacterState(name=cname, first_seen={"chapter": seq, "paragraph": pi}))
                if cs.status != "dead":
                    cs.status = "dead"
                    cs.death_event = {"chapter": seq, "paragraph": pi, "quote": quote}
                    counts["deaths"] += 1
        if not death_found and re.search(r"(?:氣絕身亡|已經死了|當場身亡|斷氣身亡|倒在血泊中沒了氣息)", p):
            m_subj = re.search(r"(?:^|[，。！？；：])([\u4e00-\u9fff]{2,3})(?=在|被|於|已|當場|倒)", p)
            if m_subj and _is_valid_char_name(m_subj.group(1)):
                cname = m_subj.group(1)
                cs = ledger.characters.setdefault(cname, CharacterState(name=cname, first_seen={"chapter": seq, "paragraph": pi}))
                if cs.status != "dead":
                    cs.status = "dead"
                    cs.death_event = {"chapter": seq, "paragraph": pi, "quote": quote}
                    counts["deaths"] += 1

        # Injury & Healing
        for m in _INJURY_RE.finditer(p):
            cname, body_part = m.group(1).rstrip("的"), m.group(2)
            if _is_valid_char_name(cname) or cname in ledger.characters:
                cs = ledger.characters.setdefault(cname, CharacterState(name=cname, first_seen={"chapter": seq, "paragraph": pi}))
                cs.injuries.append({
                    "body_part": body_part,
                    "desc": m.group(0)[:40],
                    "healed": False,
                    "chapter": seq,
                    "paragraph": pi,
                    "quote": quote,
                })
                counts["injuries"] += 1
        for m in _HEAL_RE.finditer(p):
            cname = m.group(1)
            if cname in ledger.characters:
                for inj in ledger.characters[cname].injuries:
                    if not inj.get("healed"):
                        inj["healed"] = True
                        inj["healed_chapter"] = seq

        # Appearance (left/right scar, etc.)
        for m in _APPEAR_RE.finditer(p):
            cname, part, trait = m.group(1), m.group(2), m.group(3)
            if _is_valid_char_name(cname) or cname in ledger.characters:
                cs = ledger.characters.setdefault(cname, CharacterState(name=cname, first_seen={"chapter": seq, "paragraph": pi}))
                cs.appearance.append({"part": part, "side": part[0], "trait": trait, "chapter": seq, "paragraph": pi, "quote": quote})

        # Locations
        for m in _LOC_RE.finditer(p):
            cname, place = m.group(1), m.group(2)
            if cname in ledger.characters:
                ledger.characters[cname].locations.append({"place": place, "chapter": seq, "paragraph": pi, "quote": quote})

        # Items: acquire / use / loss / count / property
        for m in _ITEM_ACQ_RE.finditer(p):
            cnt = _parse_num(m.group(1) or "")
            iname = _clean_item_name(m.group(2))
            if len(iname) < 2:
                continue
            it = ledger.items.get(iname)
            if it is None:
                it = ItemState(name=iname, canonical=iname, status="possessed", count=cnt, first_seen={"chapter": seq, "paragraph": pi})
                ledger.items[iname] = it
                counts["new_items"] += 1
            else:
                it.status = "possessed"
                if cnt is not None:
                    it.count = cnt
            it.last_seen = {"chapter": seq, "paragraph": pi}
            it.events.append({"action": "acquire", "count": cnt, "chapter": seq, "paragraph": pi, "quote": quote})

        for m in _ITEM_USE_RE.finditer(p):
            cnt = _parse_num(m.group(1) or "")
            iname = _clean_item_name(m.group(2))
            if len(iname) < 2:
                continue
            it = ledger.items.get(iname)
            if it is None:
                it = ItemState(name=iname, canonical=iname, status="possessed", count=cnt, first_seen={"chapter": seq, "paragraph": pi})
                ledger.items[iname] = it
                counts["new_items"] += 1
            it.last_seen = {"chapter": seq, "paragraph": pi}
            it.events.append({"action": "use", "count": cnt, "chapter": seq, "paragraph": pi, "quote": quote})

        for rx in (_ITEM_LOSS_RE, _ITEM_LOSS_PREFIX_RE):
            for m in rx.finditer(p):
                iname = _clean_item_name(m.group(1))
                if len(iname) < 2:
                    continue
                it = ledger.items.setdefault(
                    iname,
                    ItemState(name=iname, canonical=iname, status="lost", first_seen={"chapter": seq, "paragraph": pi}),
                )
                it.status = "consumed" if any(k in m.group(0) for k in ("用完", "用光", "耗盡", "喝光", "吃光")) else "lost"
                it.count = 0
                it.last_seen = {"chapter": seq, "paragraph": pi}
                it.events.append({"action": it.status, "count": 0, "chapter": seq, "paragraph": pi, "quote": quote})
                counts["item_losses"] += 1

        for m in _ITEM_COUNT_RE.finditer(p):
            cnt = _parse_num(m.group(1))
            iname = _clean_item_name(m.group(2))
            if len(iname) >= 2 and cnt is not None:
                it = ledger.items.setdefault(
                    iname,
                    ItemState(name=iname, canonical=iname, status="possessed", count=cnt, first_seen={"chapter": seq, "paragraph": pi}),
                )
                it.count = cnt
                it.last_seen = {"chapter": seq, "paragraph": pi}
                it.events.append({"action": "count", "count": cnt, "chapter": seq, "paragraph": pi, "quote": quote})

        for m in _ITEM_COLOR_PROP_RE.finditer(p):
            prop, iname = m.group(1), _clean_item_name(m.group(2))
            if len(iname) >= 2:
                it = ledger.items.setdefault(
                    iname,
                    ItemState(name=iname, canonical=iname, status="possessed", first_seen={"chapter": seq, "paragraph": pi}),
                )
                it.properties.append({"prop": prop, "chapter": seq, "paragraph": pi, "quote": quote})

        def _pick_clause_actor(pos: int) -> str:
            # Restrict to the same sentence/clause before pos first so another character's realm isn't blamed on 主角
            clause_start = max(p.rfind("。", 0, pos), p.rfind("！", 0, pos), p.rfind("？", 0, pos), p.rfind("；", 0, pos)) + 1
            clause_end_candidates = [idx for idx in (p.find("。", pos), p.find("！", pos), p.find("？", pos), p.find("；", pos)) if idx != -1]
            clause_end = min(clause_end_candidates) if clause_end_candidates else len(p)
            sub_clause_start = max(clause_start, p.rfind("，", 0, pos) + 1)
            local_before = p[sub_clause_start:pos]
            sent_before = p[clause_start:pos]
            sent_all = p[clause_start:clause_end]
            known_pool = list(dict.fromkeys(list(active_chars) + list(ledger.characters.keys())))
            for region in (local_before, sent_before, sent_all):
                hits = [(region.rfind(cn), cn) for cn in known_pool if cn in region]
                if hits:
                    hits.sort(key=lambda x: (-x[0], -len(x[1])))
                    return hits[0][1]
            # Fallback: look for a plausible 2-3 char Chinese name right before the realm cue in the same sentence
            nm_m = re.search(r"([\u4e00-\u9fff]{2,3})(?:早已|已|已經|剛|剛剛|才|竟然|竟|突破|達到|停在|邁入|晉升|是|乃|為|修為|境界|如今)[^，。！？；\n]{0,6}$", sent_before)
            if nm_m and _is_valid_char_name(nm_m.group(1)):
                return nm_m.group(1)
            return next((cn for cn in active_chars if cn in p), "主角")

        # Abilities / Cultivation / Stats
        for m in _CULT_RE.finditer(p):
            realm, sub = m.group(1), m.group(2)
            val = _extract_cult_val(realm, sub)
            ent = _pick_clause_actor(m.start())
            key = f"{ent}:cultivation:修為"
            st = ledger.abilities.setdefault(key, AbilityStatState(entity=ent, kind="cultivation", name="修為"))
            st.history.append({"value": val, "raw": m.group(0), "chapter": seq, "paragraph": pi, "quote": quote})
            counts["abilities"] += 1

        for m in _GAME_LV_RE.finditer(p):
            lv = int(m.group(1) or m.group(2))
            if 1 <= lv <= 999:
                ent = _pick_clause_actor(m.start())
                key = f"{ent}:game_level:等級"
                st = ledger.abilities.setdefault(key, AbilityStatState(entity=ent, kind="game_level", name="等級"))
                st.history.append({"value": lv, "raw": m.group(0), "chapter": seq, "paragraph": pi, "quote": quote})

        for m in _STAT_RE.finditer(p):
            sname, sval = m.group(1), int(m.group(2))
            key = f"主角:stat:{sname}"
            st = ledger.abilities.setdefault(key, AbilityStatState(entity="主角", kind="stat", name=sname))
            st.history.append({"value": sval, "raw": m.group(0), "chapter": seq, "paragraph": pi, "quote": quote})

        # Location distances & travel times
        for m in _DIST_RE.finditer(p):
            orig, dest, num_s, unit = m.group(1), m.group(2), m.group(3), m.group(4)
            orig = re.sub(r"^[\u4e00-\u9fff]{0,2}(?:說|道|稱|問|講|想|看|從|自)", "", orig).strip()
            num_v = float(num_s) if re.match(r"^\d+(?:\.\d+)?$", num_s) else float(_parse_num(num_s) or 0)
            if num_v <= 0:
                continue
            dist_km: Optional[float] = None
            travel_min: Optional[float] = None
            if unit == "公里":
                dist_km = num_v
            elif unit == "里":
                dist_km = num_v * 0.5
            elif unit == "公尺":
                dist_km = num_v / 1000.0
            elif unit in ("小時", "個小時"):
                travel_min = num_v * 60.0
            elif unit == "分鐘":
                travel_min = num_v
            elif unit == "時辰":
                travel_min = num_v * 120.0
            elif unit == "天":
                travel_min = num_v * 1440.0
            ledger.location_edges.append(
                LocationEdge(
                    origin=orig,
                    destination=dest,
                    distance_km=dist_km,
                    distance_raw=f"{num_s}{unit}" if dist_km is not None else "",
                    travel_minutes=travel_min,
                    travel_raw=f"{num_s}{unit}" if travel_min is not None else "",
                    chapter=seq,
                    paragraph=pi,
                    quote=quote,
                )
            )
            counts["edges"] += 1

        # World rules & foreshadowing
        if _RULE_RE.search(p) and 12 <= len(p) <= 180:
            ledger.world_rules.append(WorldRule(rule=p[:120], chapter=seq, paragraph=pi, quote=quote))
            counts["rules"] += 1
        if _FORESHADOW_RE.search(p) and 10 <= len(p) <= 160:
            fid = f"F-{seq}-{pi}"
            ledger.foreshadowing.append(ForeshadowingItem(fid=fid, kind="promise", text=p[:100], chapter=seq, paragraph=pi))
            counts["foreshadowing"] += 1


        # Round 7 fine-grained attribute facts (object_detail, quantity, tenure, writing_tool, event_date, discovery)
        for m in _ATTR_CORNER_RE.finditer(p):
            ent = (m.group(1) or "").strip() or "物件"
            val = m.group(2)
            ledger.attributes.append(AttributeFact(
                entity=ent, attr_type="object_detail", value=val,
                chapter=seq, paragraph=pi, quote=p[:180], valid_from_ch=seq,
            ))
            counts["attributes"] += 1
        for m in _ATTR_VEHICLE_RE.finditer(p):
            val = m.group(1).strip()
            ledger.attributes.append(AttributeFact(
                entity="車輛", attr_type="object_detail", value=val,
                chapter=seq, paragraph=pi, quote=p[:180], valid_from_ch=seq,
            ))
            counts["attributes"] += 1
        for m in _ATTR_QTY_RE.finditer(p):
            prefix = (m.group(1) or "").strip()
            num_s, unit_s = m.group(2), m.group(3)
            suffix = (m.group(4) or "").strip()
            if unit_s in ("個", "天", "日") and num_s in ("一", "二", "兩", "1", "2"):
                continue
            if prefix.endswith("月") or prefix.endswith("第"):
                continue
            ent = (suffix or prefix or "數量")[:8]
            ledger.attributes.append(AttributeFact(
                entity=ent, attr_type="quantity", value=f"{prefix}{num_s}{unit_s}{suffix}",
                chapter=seq, paragraph=pi, quote=p[:160], valid_from_ch=seq,
            ))
            counts["attributes"] += 1
        for m in _ATTR_TENURE_RE.finditer(p):
            ent = next((cn for cn in active_chars if cn in p), "人物")
            ledger.attributes.append(AttributeFact(
                entity=ent, attr_type="tenure", value=m.group(0),
                chapter=seq, paragraph=pi, quote=p[:180], valid_from_ch=seq,
            ))
            counts["attributes"] += 1
        for m in _ATTR_WRITING_TOOL_RE.finditer(p):
            ledger.attributes.append(AttributeFact(
                entity="書寫工具", attr_type="writing_tool", value=m.group(1),
                chapter=seq, paragraph=pi, quote=p[:180], valid_from_ch=seq,
            ))
            counts["attributes"] += 1
        for m in _ATTR_EVENT_DATE_RE.finditer(p):
            val = m.group(1).strip()
            ledger.attributes.append(AttributeFact(
                entity="事件日期", attr_type="event_date", value=val,
                chapter=seq, paragraph=pi, quote=p[:180], valid_from_ch=seq,
            ))
            counts["attributes"] += 1
        for m in _ATTR_DISCOVERY_RE.finditer(p):
            ent = next((cn for cn in active_chars if cn in p), "人物")
            ledger.attributes.append(AttributeFact(
                entity=ent, attr_type="discovery", value=m.group(0)[:36],
                chapter=seq, paragraph=pi, quote=p[:180], valid_from_ch=seq,
            ))
            counts["attributes"] += 1

        # Round 12: 1) Character past whereabouts & historical events
        _past_m = re.search(r"(火災|失火|火燒完|出事|那晚|那一夜|那天|隔天|當年|住院|住了一個禮拜|撿|帶回家|回戲院|停電)[^。！？\n]{2,45}", p)
        if _past_m:
            _actor = next((cn for cn in active_chars if cn in p), "")
            if not _actor:
                _hm = re.search(r"([\u4e00-\u9fff]{1,2}(?:伯|叔|姨|嬸|哥|姐|姊|妹|弟|爺|奶|公|婆|師父|老闆|所長|署長))", p)
                _actor = _hm.group(1) if _hm else ""
            if _actor:
                ledger.past_events.append({
                    "actor": _actor, "anchor": _past_m.group(1),
                    "action": _past_m.group(0)[:60], "chapter": seq, "paragraph": pi, "quote": p[:220],
                })
                counts["past_events"] += 1

        # Round 12: 2) Character known facts, capabilities, and official status (停職/停權/感知/心率)
        _know_m = re.search(r"(停職|停權|心率|心跳|知道[^，。！？\n]{2,20}|早就知道[^，。！？\n]{2,20}|看不到[^，。！？\n]{2,18}|感覺到[^，。！？\n]{2,18}|聽得見[^，。！？\n]{2,18}|能力[^，。！？\n]{2,18})", p)
        if _know_m:
            _actor = next((cn for cn in active_chars if cn in p), "")
            if _actor or _know_m.group(1) in ("停職", "停權"):
                ledger.known_facts.append({
                    "actor": _actor or "人物", "kind": _know_m.group(1)[:6],
                    "fact": _know_m.group(0)[:60], "chapter": seq, "paragraph": pi, "quote": p[:220],
                })
                counts["known_facts"] += 1

        # Round 12: 3) Item transfers (who gave/printed/owns) & qualitative/exact quantities
        _xfer_m = re.search(r"([\u4e00-\u9fff]{2,4})(?:拿出|遞給|交給|推給|塞給|印出來|印出|寫得最多|保管|借給|還給)([^，。！？\n]{1,22})", p)
        if _xfer_m:
            ledger.item_transfers.append({
                "item": _xfer_m.group(2)[:16], "action": _xfer_m.group(0)[:48],
                "from_actor": _xfer_m.group(1), "to_actor": next((cn for cn in active_chars if cn in _xfer_m.group(2)), ""),
                "quantity": "", "chapter": seq, "paragraph": pi, "quote": p[:220],
            })
            counts["item_transfers"] += 1
        _qual_qty_m = re.search(r"(許許多多|數不清|密密麻麻|太多|一堆|整排|十二條|[一二兩三四五六七八九十百千0-9]+(?:條|根|塊|頁|張|本|盞|隻))([^，。！？\n]{1,10})", p)
        if _qual_qty_m:
            _qobj = _qual_qty_m.group(2).strip("的了著")
            if len(_qobj) >= 1 and _qobj[0] not in "人天地時分秒年":
                ledger.item_transfers.append({
                    "item": _qobj[:10], "action": "quantity", "from_actor": "", "to_actor": "",
                    "quantity": _qual_qty_m.group(1), "chapter": seq, "paragraph": pi, "quote": p[:200],
                })
                counts["item_transfers"] += 1

        # Round 12: 4) Documents, notebooks, notices, red paper, system orders (full verbatim text)
        _doc_m = re.search(r"(巡邏簿|保命簿|藍布帳簿|名單|紅紙|告示|紙條|信|抄本|日誌|公文|第一頁|第二頁|第三頁|下一行|再下一行|【新訂單|【配送費|【系統)", p)
        if _doc_m and (re.search(r"[「『【]", p) or re.search(r"寫著|記著|印著|標著|空白|撕掉|一頁|一行", p)):
            ledger.documents.append({
                "doc_name": _doc_m.group(1), "page_or_field": _doc_m.group(1),
                "text": p[:240], "chapter": seq, "paragraph": pi, "quote": p[:260],
            })
            counts["documents"] += 1

        # Round 12: 5) Event location vs retelling location
        _evloc_m = re.search(r"(?:在|到|進|於)([\u4e00-\u9fff]{2,8}(?:所裡|辦公室|騎樓|電梯|大廳|門口|店裡|房裡|院裡|樓下|樓上|巷口|街口|病房|戲院))[^。！？\n]{0,16}(?:說|講|警告|叫進去|關門|轉述|告訴|打電話|聽見|聽到)", p)
        if _evloc_m:
            _is_retell = bool(re.search(r"轉述|告訴|講給|打電話|說起|提到", p))
            ledger.event_locations.append({
                "event": _evloc_m.group(0)[:48],
                "happened_at": "" if _is_retell else _evloc_m.group(1),
                "retold_at": _evloc_m.group(1) if _is_retell else "",
                "actors": [cn for cn in active_chars if cn in p][:3],
                "chapter": seq, "paragraph": pi, "quote": p[:220],
            })
            counts["event_locations"] += 1

        # Round 12: 6) Spatial / directional relations between landmarks
        _spat_m = re.search(r"([\u4e00-\u9fff]{2,6})(?:在另一邊|在對面|在最左邊|在最右邊|在頭頂|沿著[^，。！？\n]{1,10}走向|望過去[^，。！？\n]{1,14}|往[^，。！？\n]{1,8}方向)", p)
        if _spat_m:
            ledger.spatial_relations.append({
                "landmark_a": _spat_m.group(1), "landmark_b": "",
                "relation": _spat_m.group(0)[:50], "chapter": seq, "paragraph": pi, "quote": p[:220],
            })
            counts["spatial_relations"] += 1

    _extract_r13_chapter_facts(ledger, seq, paras, active_chars, counts)
    ledger.chapters_indexed.append(seq)
    return dict(counts)


def build_ledger(
    work_id: str,
    chapters: Sequence[Dict[str, Any]],
    work_title: str = "",
    genre_override: Optional[str] = None,
    existing_ledger: Optional[StoryLedger] = None,
) -> StoryLedger:
    ledger = existing_ledger or StoryLedger(work_id=work_id, work_title=work_title)
    if work_title and not ledger.work_title:
        ledger.work_title = work_title
    if genre_override:
        ledger.genre = genre_override
        ledger.era = "ancient" if genre_override == "純修仙" else ("game" if genre_override == "網遊" else "modern")
    elif ledger.genre == "unknown":
        g, e = detect_genre_and_era(ledger.work_title, chapters)
        ledger.genre, ledger.era = g, e
    for ch in chapters:
        extract_chapter(ledger, ch)
    return ledger
