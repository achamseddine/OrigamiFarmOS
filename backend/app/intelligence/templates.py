"""Deterministic Arabic wording of every insight's title and summary.

No model translates these: each English title or summary the insight code
writes is matched by one fixed pattern and re-worded from a fixed Arabic
template, carrying its numbers, dates and names over unchanged. A wording
with no template is returned as None (the app then shows the English, and
the test suite fails on any insight it produces without one), never a guess.

Facts keep the English wording of the records they were read from in this
release; their numbers are the same in both languages.
"""
from __future__ import annotations

import re

N = r"[-+]?\d[\d,]*(?:\.\d+)?"
SESSIONS_AR = {"morning": "الصباح", "midday": "الظهر", "evening": "المساء", "afternoon": "بعد الظهر"}


def _sessions(text: str) -> str:
    return "، ".join(SESSIONS_AR.get(s.strip(), s.strip()) for s in text.split(","))


# (English pattern, Arabic template). Named groups are copied over; a group ending in _s is a list of milking sessions.
TITLES: list[tuple[str, str]] = [
    (r"Not enough milk records to judge the herd's trend", "لا توجد سجلات حليب كافية للحكم على اتجاه القطيع"),
    (rf"Herd milk per cow down (?P<n>{N}) %", "حليب القطيع لكل بقرة انخفض {n} %"),
    (rf"Herd milk per cow up (?P<n>{N}) %", "حليب القطيع لكل بقرة ارتفع {n} %"),
    (r"Herd milk per cow is steady", "حليب القطيع لكل بقرة مستقر"),
    (r"No milk forecast yet", "لا يوجد توقع للحليب بعد"),
    (rf"Next week: about (?P<n>{N}) L a day", "الأسبوع القادم: نحو {n} لتر يوميًا"),
    (rf"(?P<n>{N}) cow\(s\) giving less milk — with the herd", "{n} بقرة تعطي حليبًا أقل — مع القطيع كله"),
    (rf"(?P<n>{N}) cow\(s\) giving less milk", "{n} بقرة تعطي حليبًا أقل"),
    (rf"(?P<a>{N}) cow-day\(s\) without a milk record and (?P<b>{N}) with a milking missing this week",
     "{a} يوم-بقرة بلا سجل حليب و{b} ينقصها حلب هذا الأسبوع"),
    (rf"(?P<a>{N}) cow-day\(s\) without a milk record this week", "{a} يوم-بقرة بلا سجل حليب هذا الأسبوع"),
    (rf"(?P<b>{N}) with a milking missing this week", "{b} يوم-بقرة ينقصها حلب هذا الأسبوع"),
    (r"Not enough records to judge (?P<name>.+)'s milk", "لا توجد سجلات كافية للحكم على حليب {name}"),
    (rf"(?P<name>.+)'s milk down (?P<n>{N}) %", "حليب {name} انخفض {n} %"),
    (r"(?P<name>.+): milkings not recorded", "{name}: حلبات غير مسجّلة"),
    (r"(?P<name>.+)'s milk is steady", "حليب {name} مستقر"),
    (r"No milk forecast for (?P<name>.+) yet", "لا يوجد توقع لحليب {name} بعد"),
    (rf"(?P<name>.+) next week: about (?P<n>{N}) L a day", "{name} الأسبوع القادم: نحو {n} لتر يوميًا"),
    (r"(?P<name>.+): feed and health records", "{name}: سجلات العلف والصحة"),
    (rf"(?P<n>{N}) feed\(s\) running short", "{n} صنف علف على وشك النفاد"),
    (r"No feed is running short", "لا يوجد علف على وشك النفاد"),
    (rf"How the last (?P<n>{N}) numbered mixes performed", "أداء آخر {n} خلطات مرقّمة"),
    (rf"(?P<n>{N}) open feed performance alert\(s\)", "{n} تنبيه مفتوح لأداء العلف"),
    (r"Feed cost against the milk", "كلفة العلف مقابل الحليب"),
    (r"Feed cost per litre cannot be worked out yet", "لا يمكن حساب كلفة العلف لكل لتر بعد"),
    (rf"Feed cost per litre up (?P<n>{N}) %", "كلفة العلف لكل لتر ارتفعت {n} %"),
    (rf"Feed cost per litre down (?P<n>{N}) %", "كلفة العلف لكل لتر انخفضت {n} %"),
    (r"Feed cost per litre is steady", "كلفة العلف لكل لتر مستقرة"),
    (r"Feed cost per litre: nothing to compare with before", "كلفة العلف لكل لتر: لا شيء للمقارنة به قبلها"),
    (rf"(?P<n>{N}) cow\(s\) cost more in feed per litre than the herd", "{n} بقرة كلفة علفها لكل لتر أعلى من القطيع"),
    (r"No cow stands out on feed cost per litre", "لا توجد بقرة تبرز في كلفة العلف لكل لتر"),
    (rf"(?P<n>{N}) % of the feed fed has a measured intake", "{n} % من العلف المقدَّم كميته المأكولة مقاسة"),
    (rf"(?P<n>{N}) feed price change\(s\) and supplier difference\(s\)", "{n} تغيّر في أسعار العلف وفروق بين الموردين"),
    (r"The mix fed to the herd changed", "تغيّرت الخلطة المقدَّمة للقطيع"),
    (r"(?P<name>.+): early warning", "{name}: إنذار مبكر"),
    (rf"Milk fell in (?P<n>{N}) animals together: one investigation", "انخفض الحليب عند {n} حيوانات معًا: تحقيق واحد"),
    # v0.8.32 — crops, buying, money and the chains across them
    (rf"(?P<n>{N}) crop cycle\(s\) below comparable cycles", "{n} دورة زراعية أدنى من الدورات المماثلة"),
    (r"Crop cycles: yield, cost and water per m²", "الدورات الزراعية: الإنتاج والكلفة والمياه لكل م²"),
    (r"No crop cycle has a harvest to judge yet", "لا توجد دورة زراعية فيها حصاد يمكن الحكم عليه بعد"),
    (rf"(?P<n>{N}) crop cycle\(s\) with costs or area missing", "{n} دورة زراعية تنقصها تكاليف أو مساحة"),
    (rf"(?P<n>{N}) crop cycle\(s\): more water, lower yield or margin", "{n} دورة زراعية: مياه أكثر وإنتاج أو هامش أقل"),
    (rf"(?P<n>{N}) item\(s\) to buy soon", "{n} صنف يجب شراؤه قريبًا"),
    (r"Nothing needs buying yet", "لا شيء يحتاج إلى شراء بعد"),
    (rf"About (?P<n>{N}) USD of purchases needed", "مشتريات مطلوبة بنحو {n} دولار"),
    (rf"(?P<n>{N}) item\(s\) cheaper from another quote", "{n} صنف أرخص بحسب عرض سعر آخر"),
    (rf"(?P<n>{N}) item\(s\) used much faster than usual", "{n} صنف يُستهلك أسرع بكثير من المعتاد"),
    (r"Farm margins for (?P<m>\d{4}-\d{2})", "هوامش المزرعة لشهر {m}"),
    (r"Dairy margins for (?P<m>\d{4}-\d{2})", "هوامش قسم الحليب لشهر {m}"),
    (r"Costs in (?P<m>\d{4}-\d{2}): nothing to compare with", "تكاليف {m}: لا شيء للمقارنة به"),
    (r"Costs in (?P<m>\d{4}-\d{2}) close to the month before", "تكاليف {m} قريبة من الشهر السابق"),
    (rf"Costs up (?P<n>{N}) % on the month before", "التكاليف ارتفعت {n} % عن الشهر السابق"),
    (rf"Costs down (?P<n>{N}) % on the month before", "التكاليف انخفضت {n} % عن الشهر السابق"),
    (rf"(?P<n>{N}) cost line\(s\) well above usual", "{n} بند تكلفة أعلى بكثير من المعتاد"),
    (r"Lot (?P<lot>.+): where it went and who ate it", "الدفعة {lot}: أين ذهبت ومن أكل منها"),
    (r"(?P<name>.+) dearer: followed to the dairy's feed cost", "{name} أغلى: متابعة الأثر حتى كلفة علف قسم الحليب"),
    (r"(?P<name>.+): faster use brings a purchase forward", "{name}: الاستهلاك الأسرع يقدّم موعد الشراء"),
]

SUMMARIES: list[tuple[str, str]] = [
    (rf"(?P<a>{N}) L per cow per day in the last week against (?P<b>{N}) L in the two weeks before \((?P<c>{N}) %\)\.",
     "{a} لتر لكل بقرة يوميًا في الأسبوع الأخير مقابل {b} لتر في الأسبوعين السابقين ({c} %)."),
    (rf"(?P<a>{N}) complete day\(s\) in the last (?P<r>{N}) and (?P<b>{N}) in the (?P<s>{N}) before\. A cow-day counts only when every routine "
     rf"milking \((?P<rt_s>[^)]*)\) is recorded; a farm day counts when at least (?P<p>{N}) % of the cows in milk have a complete cow-day\.",
     "{a} يومًا مكتملًا في آخر {r} أيام و{b} في الـ{s} يومًا السابقة. يُحتسب يوم البقرة فقط إذا سُجّلت كل حلبات الروتين ({rt_s})، "
     "ويُحتسب يوم المزرعة إذا كان لـ{p} % على الأقل من الأبقار الحلوب يوم مكتمل."),
    (rf"A forecast needs at least (?P<a>{N}) recorded days; there are (?P<b>{N})\.", "يحتاج التوقع إلى {a} يومًا مسجّلًا على الأقل؛ الموجود {b}."),
    (r"Fewer than 3 of the last 7 days are recorded: too little recent history to forecast from\.",
     "أقل من 3 من آخر 7 أيام مسجّلة: التاريخ القريب لا يكفي للتوقع."),
    (r"The gaps leave no past week to test a forecast against\.", "الفجوات لا تترك أسبوعًا سابقًا لاختبار التوقع عليه."),
    (r"The backtest could not score any method\.", "لم يتمكن الاختبار الرجعي من تقييم أي طريقة."),
    (rf"(?P<a>{N}) L per cow per day for (?P<b>{N}) cows in milk, ±(?P<c>{N}) L per cow from past accuracy\.",
     "{a} لتر لكل بقرة يوميًا لـ{b} بقرة حلوب، ±{c} لتر لكل بقرة حسب دقة التوقعات السابقة."),
    (r"Each drop is judged on her last 3 whole days against her 14 before, with what her records show around it\.",
     "يُحكم على كل انخفاض من آخر 3 أيام كاملة مقابل الـ14 يومًا قبلها، مع ما تُظهره سجلاتها حوله."),
    (r"Missing records are not zero milk, and a morning without its evening is not a whole day: these cow-days are left out of every average and forecast\.",
     "السجل الناقص ليس حليبًا صفرًا، والصباح بلا مسائه ليس يومًا كاملًا: هذه الأيام مستبعدة من كل متوسط وتوقع."),
    (rf"(?P<a>{N}) L per day against (?P<b>{N}) L \((?P<c>{N}) %\)\.", "{a} لتر يوميًا مقابل {b} لتر ({c} %)."),
    (rf"From (?P<a>{N}) complete days; past forecasts were off by (?P<b>{N}) L a day on average\.",
     "من {a} يومًا مكتملًا؛ أخطأت التوقعات السابقة بمعدل {b} لتر يوميًا."),
    (r"What her records show besides milk\.", "ما تُظهره سجلاتها غير الحليب."),
    (rf"Her recorded litres fell to (?P<a>{N}) L a day from (?P<b>{N}) L, but her litres per milking held: missing records, not a judged drop\.",
     "انخفضت اللترات المسجّلة إلى {a} لتر يوميًا من {b} لتر، لكن لترات كل حلبة بقيت كما هي: سجلات ناقصة، وليس انخفاضًا مثبتًا."),
    (rf"Fewer than (?P<a>{N}) recent or (?P<b>{N}) earlier days of milk records: no drop can be judged\.",
     "أقل من {a} أيام حديثة أو {b} أيام سابقة من سجلات الحليب: لا يمكن الحكم على أي انخفاض."),
    (r"Available stock \(reservations and quarantine taken off\) against the daily demand of the feeding programs, or past use where no program says\.",
     "المخزون المتاح (بعد خصم الحجوزات والحجر) مقابل الطلب اليومي لبرامج التغذية، أو الاستهلاك السابق حيث لا يوجد برنامج."),
    (rf"(?P<a>{N}) feed\(s\) with a known demand all have enough cover for their lead time\.",
     "كل الأعلاف ذات الطلب المعروف ({a}) يكفي مخزونها لمدة التوريد."),
    (r"Each mix is scored by the feed performance engine against its formula, the intake and the milk of the animals that ate it\.",
     "يقيّم محرك أداء العلف كل خلطة مقابل تركيبتها والكمية المأكولة وحليب الحيوانات التي أكلتها."),
    (r"Raised by the feed performance engine; each names its evidence\.", "صادرة عن محرك أداء العلف؛ كل تنبيه يذكر أدلته."),
    (rf"(?P<a>{N}) USD of feed per litre over the last (?P<b>{N}) days\.", "{a} دولار علف لكل لتر في آخر {b} أيام."),
    (r"Feed cost per litre cannot be worked out yet\.", "لا يمكن حساب كلفة العلف لكل لتر بعد."),
    (r"It needs priced feeding records and milk records in the same days\.", "يحتاج إلى سجلات تغذية مسعّرة وسجلات حليب في الأيام نفسها."),
    (rf"(?P<a>{N}) USD of feed per litre over the last (?P<b>{N}) days against (?P<c>{N}) USD the (?P<d>{N}) before\.",
     "{a} دولار علف لكل لتر في آخر {b} يومًا مقابل {c} دولار في الـ{d} يومًا السابقة."),
    (rf"(?P<a>{N}) USD of feed per litre over the last (?P<b>{N}) days; nothing to compare with before\.",
     "{a} دولار علف لكل لتر في آخر {b} يومًا؛ لا شيء للمقارنة به قبلها."),
    (rf"Each cow's feed per litre over the last (?P<a>{N}) days against the herd's median of (?P<b>{N}) USD\.",
     "علف كل بقرة لكل لتر في آخر {a} يومًا مقابل الوسيط في القطيع البالغ {b} دولار."),
    (r"Feed cost per litre counts what was offered; where intake was weighed, what was eaten and refused is known\.",
     "كلفة العلف لكل لتر تحسب ما قُدِّم؛ وحيث وُزنت الكمية المأكولة، يُعرف ما أُكل وما رُفض."),
    (rf"Bought lots of the last (?P<a>{N}) days: each feed's latest price against its previous lot, and its suppliers against each other\.",
     "الدفعات المشتراة في آخر {a} يومًا: آخر سعر لكل علف مقابل دفعته السابقة، وموردوه مقارنةً ببعضهم."),
    (rf"A new formula version was fed in the last (?P<a>{N}) days; set beside the herd's milk at the same time, as an association\.",
     "قُدِّمت نسخة تركيبة جديدة في آخر {a} يومًا؛ وُضعت بجانب حليب القطيع في الوقت نفسه، كارتباط لا كسبب."),
    (rf"(?P<a>{N}) anomaly\(ies\) and (?P<b>{N}) observation\(s\) in the last (?P<c>{N}) days\. Not a diagnosis: the vet decides\.",
     "{a} شذوذ و{b} ملاحظة في آخر {c} أيام. هذا ليس تشخيصًا: القرار للطبيب البيطري."),
    (rf"(?P<a>{N}) finding\(s\) support the leading explanation and (?P<b>{N}) contradict it; (?P<c>{N}) animal\(s\) could not be judged\. "
     r"An association in the records, not a proven cause\.",
     "{a} معطى يدعم التفسير الأرجح و{b} يناقضه؛ {c} حيوان تعذّر الحكم عليها. ارتباط في السجلات، لا سبب مثبت."),
    (rf"No explanation is shared by most of the animals whose milk fell; (?P<c>{N}) animal\(s\) could not be judged\. "
     r"An association in the records, not a proven cause\.",
     "لا يوجد تفسير مشترك بين معظم الحيوانات التي انخفض حليبها؛ {c} حيوان تعذّر الحكم عليها. ارتباط في السجلات، لا سبب مثبت."),
    # v0.8.32 — crops, buying, money and the chains across them
    (r"Each cycle is compared with the median of this farm's other cycles of the same crop; a gap is more than 15 %\. "
     r"Compared within the farm, not against an outside benchmark\.",
     "تُقارن كل دورة بوسيط الدورات الأخرى للمحصول نفسه في هذه المزرعة؛ الفرق المعتبر أكثر من 15 %. المقارنة داخل المزرعة، لا مع معيار خارجي."),
    (rf"(?P<a>{N}) cycle\(s\) with a harvest, each read from its own records: inputs out of stock at their cost, labour, irrigation and expenses on the cycle\.",
     "{a} دورة فيها حصاد، كل منها من سجلاتها: المدخلات المصروفة من المخزون بكلفتها، والعمل، والري، والمصاريف على الدورة."),
    (rf"(?P<a>{N}) cycle\(s\) have costs recorded and nothing harvested: yield and margin cannot be worked out yet\.",
     "{a} دورة سُجّلت لها تكاليف ولم يُحصد منها شيء: لا يمكن حساب الإنتاج والهامش بعد."),
    (r"A cost that is not recorded is not counted as zero: these cycles' margins stay incomplete until it is\.",
     "التكلفة غير المسجّلة لا تُحسب صفرًا: تبقى هوامش هذه الدورات ناقصة حتى تُسجَّل."),
    (r"Water and its pumping cost set beside the yield and the margin of the same cycle: an association in the records, not a proven cause\.",
     "المياه وكلفة ضخّها بجانب إنتاج الدورة نفسها وهامشها: ارتباط في السجلات، لا سبب مثبت."),
    (r"Feed, medicines and farm inputs below the farm's minimum or reorder point, or whose available stock will not last their lead time, "
     r"with the quote Origami would look at first and its expected cost\. Nothing is ordered: the manager decides in the usual purchase workflow\.",
     "أعلاف وأدوية ومدخلات زراعية تحت الحد الأدنى أو نقطة إعادة الطلب في المزرعة، أو لا يكفي مخزونها المتاح لمدة التوريد، مع عرض السعر الذي يبدأ به Origami وكلفته المتوقعة. لا يُطلب شيء: المدير يقرر في مسار الشراء المعتاد."),
    (rf"(?P<a>{N}) item\(s\) with a known use all have enough cover for their lead time\.",
     "كل الأصناف ذات الاستهلاك المعروف ({a}) يكفي مخزونها لمدة التوريد."),
    (r"What buying the items running short would cost at the quotes Origami would look at first — cash the farm will need, not money spent\.",
     "كلفة شراء الأصناف الناقصة بحسب عروض الأسعار التي يبدأ بها Origami — نقد ستحتاجه المزرعة، لا مال صُرف."),
    (r"The last price paid is more than 10 % above a current quote for the same item\. Check the quote's quality record and terms before changing supplier\.",
     "آخر سعر مدفوع أعلى بأكثر من 10 % من عرض سعر حالي للصنف نفسه. راجِع سجل جودة العرض وشروطه قبل تغيير المورد."),
    (r"Use over the last 7 days is at least twice the usual daily use of the 28 days before\. Check for a recording or count error, waste or a leak before treating it as real demand\.",
     "الاستهلاك في آخر 7 أيام ضعف الاستهلاك اليومي المعتاد في الـ28 يومًا السابقة على الأقل. تحقّق من خطأ تسجيل أو جرد أو هدر أو تسرّب قبل اعتباره طلبًا حقيقيًا."),
    (r"Gross margin is revenue less direct inputs; contribution margin is revenue less every cost recorded against the activity; "
     r"net profit is all revenue less all recorded costs, and is provisional while a cost is known to be missing\.",
     "الهامش الإجمالي هو الإيراد ناقص المدخلات المباشرة؛ هامش المساهمة هو الإيراد ناقص كل تكلفة مسجّلة على النشاط؛ صافي الربح هو كل الإيرادات ناقص كل التكاليف المسجّلة، ويبقى مؤقتًا ما دامت هناك تكلفة معروف أنها ناقصة."),
    (r"Milk value less feed is the dairy's gross margin; less medicine, vet, labour and power it is its contribution margin\. "
     r"Neither is profit: general costs are not taken off\.",
     "قيمة الحليب ناقص العلف هي الهامش الإجمالي لقسم الحليب؛ وناقص الدواء والبيطري والعمل والطاقة هي هامش مساهمته. وليس أيٌّ منهما ربحًا: التكاليف العامة غير مخصومة."),
    (r"(?P<m>\d{4}-\d{2}) against (?P<p>\d{4}-\d{2}), whole months from the books; the cost lines that moved most are named\.",
     "{m} مقابل {p}، أشهر كاملة من الدفاتر؛ مع ذكر بنود التكلفة الأكثر تغيّرًا."),
    (r"A cost line at least 1\.5 times its average of the three months before \(and more than 20 USD above it\)\. "
     r"It may be a real change, a one-off or a recording error: the records say which\.",
     "بند تكلفة يعادل 1.5 مرة على الأقل متوسطه في الأشهر الثلاثة السابقة (وأعلى منه بأكثر من 20 دولارًا). قد يكون تغيّرًا حقيقيًا أو حالة لمرة واحدة أو خطأ تسجيل: السجلات تبيّن ذلك."),
    (r"Followed from the lot to its mixes, the animals fed them and their milk since\. Links in the records, not a proven cause\.",
     "تتبّع من الدفعة إلى خلطاتها والحيوانات التي أكلتها وحليبها منذ ذلك الحين. روابط في السجلات، لا سبب مثبت."),
    (r"The new lot's price, set beside what the dairy spent on feed and its milk value over feed in the same windows\. Links in the records, not a proven cause\.",
     "سعر الدفعة الجديدة بجانب ما صرفه قسم الحليب على العلف وقيمة الحليب فوق العلف في الفترتين نفسيهما. روابط في السجلات، لا سبب مثبت."),
    (r"Use rose, so the stock runs out sooner and a purchase is needed earlier\. Links in the records, not a proven cause\.",
     "ارتفع الاستهلاك، فينفد المخزون أبكر ويلزم الشراء أبكر. روابط في السجلات، لا سبب مثبت."),
]

_TITLES = [(re.compile(rf"^{p}$"), a) for p, a in TITLES]
_SUMMARIES = [(re.compile(rf"^{p}$"), a) for p, a in SUMMARIES]


def _render(text: str, table) -> str | None:
    for rx, ar in table:
        m = rx.match(text or "")
        if m:
            g = {k: (_sessions(v) if k.endswith("_s") else v) for k, v in m.groupdict().items()}
            return ar.format(**g)
    return None


def arabic(title: str, summary: str) -> dict:
    """{"title", "summary"} in Arabic; a part without a template is None."""
    return {"title": _render(title, _TITLES), "summary": _render(summary, _SUMMARIES)}
