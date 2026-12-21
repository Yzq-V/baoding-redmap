"""注册密码规则。

规则集中在此，后端校验与前端提示共用同一套口径，避免"页面说可以、
提交却报错"的不一致。
"""
import re

PASSWORD_MIN = 8
PASSWORD_MAX = 32

# 常见弱口令（小写比较）
WEAK_PASSWORDS = {
    '12345678', '123456789', '1234567890', '123456abc', '87654321',
    'password', 'password1', 'password123', 'passw0rd', 'p@ssw0rd',
    'qwerty123', 'qwertyuiop', 'qwerty1234', 'asdfghjkl', 'asdf1234',
    'zxcvbnm123', '1qaz2wsx', '1qaz2wsx3edc', 'abc12345', 'abcd1234',
    'a1234567', 'a12345678', 'aa123456', 'aaa111111', 'admin123',
    'admin1234', 'admin888', 'root1234', 'test1234', 'test123456',
    '11111111', '00000000', '88888888', '66666666', '12341234',
    'iloveyou', 'woaini1314', 'woaini520', '5201314520', '5201314abc',
    'letmein1', 'welcome1', 'welcome123', 'changeme', 'secret123',
}

# 连续序列（含反向）一律拒绝：1234、abcd、qwer、asdf、zxcv
SEQUENCES = ('0123456789', 'abcdefghijklmnopqrstuvwxyz', 'qwertyuiop', 'asdfghjkl', 'zxcvbnm')


def check_password(password, username=''):
    """校验密码强度，返回 (ok, message)。"""
    password = password or ''
    if len(password) < PASSWORD_MIN:
        return False, '密码至少 %d 位' % PASSWORD_MIN
    if len(password) > PASSWORD_MAX:
        return False, '密码最多 %d 位' % PASSWORD_MAX
    if re.search(r'\s', password):
        return False, '密码不能包含空格'
    if not re.search(r'[A-Za-z]', password) or not re.search(r'\d', password):
        return False, '密码要同时包含字母和数字'

    low = password.lower()
    if low in WEAK_PASSWORDS:
        return False, '这个密码太常见了，换一个'
    if len(set(password)) == 1:
        return False, '密码不能是同一个字符重复'
    if re.search(r'(.)\1{4,}', password):
        return False, '密码里不要有 5 个以上连续重复的字符'

    for seq in SEQUENCES:
        for i in range(len(seq) - 3):
            chunk = seq[i:i + 4]
            if chunk in low or chunk[::-1] in low:
                return False, '密码里不要用连续字符（如 1234、abcd）'

    if username and len(username) >= 3 and username.lower() in low:
        return False, '密码里不要包含用户名'

    return True, ''


def strength(password):
    """粗算强度 0~4，供前端画条：越长、字符种类越多越强。"""
    password = password or ''
    if not password:
        return 0
    score = 0
    if len(password) >= PASSWORD_MIN:
        score += 1
    if len(password) >= 12:
        score += 1
    kinds = sum(bool(re.search(p, password)) for p in (r'[a-z]', r'[A-Z]', r'\d', r'[^A-Za-z0-9]'))
    if kinds >= 2:
        score += 1
    if kinds >= 3:
        score += 1
    return min(score, 4)
