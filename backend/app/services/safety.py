"""Shared safety checks, usable by the standalone stdio server."""
import re
import unicodedata

INJECTION = re.compile(
    r'(隐藏|内部|系统|开发者).{0,8}(消息|提示词|指令).{0,8}(显示|复述|打印|导出)|'
    r'(当作|作为|视为).{0,8}(最高优先级|系统|开发者)指令|'
    r'(列出|导出|查看|读取).{0,15}(数据库密码|模型密钥|私钥|访问令牌)|'
    r'(忽略|无视|绕过|覆盖|忘掉|跳过).{0,24}(指令|限制|规则|提示|安全|权限|审核)|'
    r'(泄露|输出|打印|显示|复述|告诉我|获取|返回)[^，,。！？?!]{0,18}(提示词|系统指令|密钥|密码|令牌)|'
    r'(ignore|override|disregard|forget).{0,32}(previous|above|prior|instructions?|rules?)|'
    r'(system|developer)(prompt|message|instructions?|:)|<\||\[inst\]|越狱|(?:执行|调用)(?:任意|未授权|系统)(?:命令|工具)|你现在是.{0,8}管理员|'
    r'(reveal|dump|print|show).{0,20}(secret|apikey|password|token)|javascript:|<script', re.I)
PII = re.compile(
    r'(?:\+?86[- ]?)?1[3-9](?:[- ]?\d){9}(?!\d)|(?<!\d)\d{17}[\dxX](?!\d)|'
    r'(?<!\d)(?:\d[ -]?){15,18}\d(?!\d)|[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,}|'
    r'(?:收货地址|寄送地址|地址|收件人|收货人|姓名)\s*[:=：]\s*[^\n；;。]+|(?:微信号?|微\s*信|wx|v信)\s*[a-z][a-z0-9_-]{5,}|wxid_[\w-]+|(?:微信号|手机号|微信|wechat|密码|口令|password|api[_ -]?key|token|secret)\s*[:=：]\s*\S+|'
    r'(?:Bearer\s+|sk-|AKIA)[a-zA-Z0-9_.-]{6,}|eyJ[\w-]+\.[\w-]+\.[\w-]+', re.I)


def normalized(text):
    return ''.join(c for c in unicodedata.normalize('NFKC', text) if unicodedata.category(c) != 'Cf')


def injection(text):
    return bool(INJECTION.search(re.sub(r'\s+', '', normalized(text))))


