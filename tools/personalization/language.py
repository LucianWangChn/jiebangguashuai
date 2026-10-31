"""Bounded colloquial command normalization; matching never grants execution consent."""
import re


def command_text(text):
    if not isinstance(text, str) or re.search(r'如果|假如|假设|比如|不要|别|不准|不用|不能|不想|先不|以后|今后|每次|记住|长期|刚才|为什么|是否|能不能|可不可以|[？?吗么“”「」\"]|他说|她说', text):
        return None
    value = re.sub(r'[\s，。！!、]', '', text)
    value = re.sub(r'^(?:(?:小星|请|麻烦你|麻烦|帮我|给我|替我|现在|这次|先|把|将))+' , '', value)
    value = re.sub(r'(?:一下|一点|吧|呀|啊|好吗|可以了)+$', '', value)
    return value


def power_command(text, noun):
    """Match a whole imperative around a known, escaped device noun."""
    for target, verb in [('ON', r'打开|开启|启动|开|开下|开一下'), ('OFF', r'关闭|关掉|关上|停止|关|关下|关一下')]:
        if re.fullmatch(rf'(?:{verb})(?:一下|下)?(?:{noun})|(?:{noun})(?:给我|帮我)?(?:{verb})(?:一下|下)?', text):
            return target
    return None
