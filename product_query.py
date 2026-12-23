"""Keep competing interpretations of a listing separate until matching."""
from dataclasses import dataclass
from functools import lru_cache
import re

import product_labels as labels
import source_identity as identity


# Location and sales copy are not evidence about the shape of the item.
REGION = re.compile(
    r'华北|华东|东北|西南|西北|华南|华中|北京|天津|上海|重庆|河北|河南|山东|山西|'
    r'江苏|浙江|安徽|江西|福建|广东|广西|云南|贵州|四川|陕西|青海|宁夏|新疆|西藏|'
    r'辽宁|吉林|黑龙江|内蒙古|湖北|湖南|海南|甘肃|台湾|香港|澳门|'
    r'广州|深圳|成都|杭州|南京|武汉|青岛|西安|长沙|厦门|苏州|郑州|济南|潮汕')
PREFIX = re.compile(
    r'^(?:【[^】]{1,16}】|[！!，,、·]|正宗|官方正品|老式|手工|特产|特级|新货|农家|无糖|低脂|纯手工|' +
    REGION.pattern + r')+')
BOUNDARY = re.compile(
    r'官方|旗舰|正品|正宗|手工|特产|农家|新货|新款|净含量|新鲜上市|开袋|即食|熟食|'
    r'零添加|无添加|低脂|无糖|纯天然|独立包装|[，,、/！!（(【\d]')
CONTEXT = re.compile(r'搭配|适用|适合|用来做|可做|配料|用于|专用|家用|赠送|附送|内含|另配')
ACCESSORY = re.compile(r'调味包|配料包|调料包|酱料包|料包|赠品|配件|替换装')
BROAD = {'杂粮', '粗粮', '谷物', '主食', '配料', '调料', '食品', '零食', '配件', '料包'}
ENDING = re.compile(r'罐头|面条|米粉|面粉|肉干|面包|调味料|调料包|酱料包|'
                    r'[面豆米饼糕糖茶酱粉粥肉油笋丸乳奶干果仁片酥馅汤汁卷]')
TERMINAL = re.compile(r'粉|酱|料|饼|糕|包|机|模具|盒|夹心|茶|汁|馅|干(?![拌炒煮])|片|罐头|豉|蘸料|调料|调味|面(?!条)')
SHELLED = re.compile(r'不带壳|无壳|去壳|脱壳|已剥壳|剥好')
IN_SHELL = re.compile(r'(?<!不)带壳|未剥壳|连壳|保留外壳')
# Resolve finished forms before a label embedded in a different compound.
FINISH = re.compile(r'脆片|酥饼|曲粉|粉剂|蛋糕|饼干|酱汁|盐卤|糕(?!点)|粉|酱|皮(?!薄)|罐头|糖(?!友|尿|人|控|分)|丸|糍粑')
QUALIFIERS = re.compile(r'特辣|微辣|不辣|原味|切片|整颗|带壳|去壳|去皮|脱皮|'
                        r'独立包装|袋装|瓶装|罐装|散装|\d+(?:\.\d+)?(?:克|毫升|g|kg)')


# Only remove claims which cannot change the visible subject of a local preview.
CLAIM = re.compile(r'^(?:有机|认证|特级|一级|优质|精选|天然|非转基因|地理标志|原产地|产地直发)+')
SHAPE = re.compile(r'月牙|半月形|波浪形|螺旋形|宽条|宽片|细丝|整颗|环片|脆片|干片')
PROCESS = re.compile(r'烘焙|烤制|烘烤|烤|油炸|冻干|晒干|烟熏|糖炒|盐焗|蒸晒|压缩')
COLOUR = re.compile(r'[黑白紫红绿黄蓝]色?')
READY = re.compile(r'开袋即食|开盖即食|即食|沙拉|沙律')
AUXILIARY = re.compile(r'(?:凝固|膨松|发酵|增稠|着色)剂|预拌粉|发酵粉|制作用料|专用粉')
ROLES = (('外形', SHAPE), ('工艺', PROCESS), ('用途', READY), ('配套', ACCESSORY),
         ('辅料', AUXILIARY), ('修饰', CLAIM))


@dataclass(frozen=True)
class Query:
    title: str
    head: str
    terms: tuple
    attributes: tuple
    accessories: tuple
    uses: tuple
    legacy: str
    leading: str

    @property
    def spans(self):
        """Offsets refer to the normalized title, including retained usage phrases."""
        return tuple((role, m.start(), m.end(), m[0])
                     for role, pattern in ROLES for m in pattern.finditer(self.title))

    def phrase(self, term):
        # A use or gift following the main phrase does not describe its physical form.
        main = ACCESSORY.split(CONTEXT.split(self.title, 1)[0], 1)[0]
        if term and term in self.head and term in main:
            return self.head
        return main if term and term in main else term

    def modifier(self, term):
        if not term or term not in self.head:
            return self.head
        prefix = CLAIM.sub('', self.head.partition(term)[0])
        if prefix.startswith('老') and REGION.fullmatch(prefix[1:]):
            return ''
        return prefix

    def presentation_prefix(self, term):
        """Shop copy is relevant only after the subject itself has been verified."""
        if not term:
            return False
        if term not in self.head:
            return bool(re.search(r'[！!]' + re.escape(term), self.title)
                        and not labels.NAMES.search(self.head))
        prefix = self.modifier(term)
        return bool(REGION.search(prefix) and not labels.NAMES.search(prefix)
                    and not re.search(r'味|色|混合|鲜|熟|生|[壳皮]|干制', prefix)
                    and not SHAPE.search(prefix) and not PROCESS.search(prefix))

    def auxiliary_for(self, term):
        if not term or term not in self.title:
            return False
        before, _, after = self.head.partition(term)
        if (AUXILIARY.match(after) or AUXILIARY.search(before)
                or re.search(re.escape(term) + r'专用(?:粉|剂|料|模具)', self.title)):
            return True
        # Do not turn the last character of a marketing claim into a product.
        if FINISH.fullmatch(after):
            return True
        # Reversed compound plus an explicit use marker, e.g. XY … Y专用 … YX.
        return bool(2 <= len(before) <= 5 and self.head.endswith(term)
                    and term + before in self.title[len(self.head):]
                    and re.search(r'专用|制作|家用', self.title))

    def primary(self):
        return self.leading or self.legacy

    def leads(self, word, term):
        if not word or word in BROAD or len(term) < 2:
            return False
        # These are recall hints only. A short label cannot prove extra attributes.
        core = re.sub(r'(?<=.)[大中小](?=.$)', '', term)
        return (word == core or term.endswith(word) or
                (word in self.terms and self.describes(word)) or
                (word.endswith('条') and word[:-1] == term[-1:]) or
                (word in self.head and word in term))

    def colour(self, term):
        prefix = self.modifier(term) if term and term in self.head else ''
        modifier = re.sub(r'^(?:炒熟|烘焙|新鲜|纯|熟|生)+', '', prefix)
        return COLOUR.fullmatch(modifier)

    def variant_state(self, term, observed):
        """Distinguish an unobserved variant from a contradictory one."""
        if not term or term not in self.head:
            return 'unspecified'
        prefix = self.modifier(term)
        colour = self.colour(term)
        flavour = re.search(r'([一-鿿]{1,2}味)(?:的)?[^味]{0,2}$', prefix)
        if colour:
            values = set(re.findall(r'([黑白紫红绿黄蓝])色?' + re.escape(term), observed))
            wanted = colour[0][0]
        elif flavour:
            wanted = flavour[1]
            values = set(re.findall(r'原味|[一-鿿]{1,2}味(?=的?[^味]{0,2}' +
                                    re.escape(term) + r'|$)', observed))
            if wanted in observed:
                values.add(wanted)
        else:
            return 'unspecified'
        if values - {wanted}:
            return 'conflict'
        return 'supported' if wanted in values else 'unknown'

    def missing_variant(self, term, observed):
        return self.variant_state(term, observed) in ('unknown', 'conflict')

    def describes(self, word):
        """A longer compound in the main phrase can disambiguate a shorter label."""
        if len(word) < 2 or word in BROAD or word not in self.head:
            return False
        start = self.head.index(word)
        return (start <= 4 and not identity.RELATED.search(self.head[:start])
                and not TERMINAL.match(self.head[start + len(word):]))


def leading_noun(head):
    # A sequence of finished goods can precede both accessories and usage examples.
    for match in ENDING.finditer(head):
        end = match.end()
        if not 2 <= end <= 8 or TERMINAL.match(head[end:]):
            continue
        if end < len(head) and head[end] == head[end-1]:
            continue
        return head[:end]
    return ''


@lru_cache(maxsize=2048)
def parse(title):
    text = labels.normalize_name(title)
    prefix = PREFIX.sub('', text)
    parts = CONTEXT.split(prefix)
    head = BOUNDARY.split(parts[0], 1)[0]
    mentions = tuple(m[0] for m in labels.NAMES.finditer(text))
    legacy = labels.standard(labels.specific_name(text) or identity.product_term(text))
    noun = leading_noun(head)
    leading = ''
    # An accessory or umbrella category cannot displace a preceding finished item.
    if noun and noun not in BROAD and noun not in identity.NOISE:
        weak = not legacy or legacy in BROAD or legacy in identity.NOISE
        late = legacy not in head and legacy in text and len(noun) >= 3
        if (weak or late) and not ACCESSORY.fullmatch(noun) and not head.startswith(('不含', '非', '不是')):
            leading = noun
    if leading and re.search('调味料|调料包|蘸料|腌料', head[len(leading):]):
        leading = ''
    if head.endswith(('速食汤', '冲泡汤', '曲粉')) and 2 < len(head) <= 8:
        leading = head
    if legacy and legacy in head and not leading:
        start = head.index(legacy)
        stop = start + len(legacy)
        finish = FINISH.match(head, stop)
        if finish and stop < 9 and not ACCESSORY.match(head, stop):
            leading = head[:finish.end()]
    words = tuple(dict.fromkeys(w for w in (noun, head, *mentions, legacy) if w))
    return Query(text, head, words, tuple(QUALIFIERS.findall(text)),
                 tuple(ACCESSORY.findall(text)), tuple(parts[1:]), legacy, leading)
