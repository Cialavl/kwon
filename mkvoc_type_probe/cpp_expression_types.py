"""Scalar expression types for the Windows x64 data model."""
import re
from ifc_cpp import T, Unsupported, check


FLOAT = ('float','double','long double')
SMALL = ('bool','char','char8_t','char16_t','wchar_t','signed char','unsigned char','short','unsigned short')
INTEGERS = ('int','unsigned int','long','unsigned long','long long','unsigned long long')


def fundamental(spec):
    terms = [n.text for n in spec.parent.children if n.role==spec.role and n.kind in
             ('SizeTypeSpecifier','SignTypeSpecifier','IntegralTypeSpecifier','FloatingPointTypeSpecifier')]
    if len(terms)==1 and terms[0] not in ('signed','unsigned'):
        return T(terms[0])
    sign = 'unsigned ' if 'unsigned' in terms else ''
    if 'char' in terms:
        return T((sign or 'signed ')+'char')
    if 'double' in terms:
        return T('long double' if 'long' in terms else 'double')
    base = 'short' if 'short' in terms else ' '.join(['long']*terms.count('long')) or 'int'
    return T(sign+base)


def integer(text):
    matched = re.fullmatch(r"(0x[0-9a-f]+|0b[01]+|0[0-7]*|[1-9][0-9]*)(u?(?:ll?|z)?|(?:ll?|z)u?)",
                           text.replace("'",'').lower())
    check(matched,'unsupported integer literal')
    digits,suffix = matched.groups()
    decimal = not digits.startswith('0') or digits=='0'
    base = 10 if decimal else 16 if digits.startswith('0x') else 2 if digits.startswith('0b') else 8
    value = int(digits,base)
    signed = 'u' not in suffix
    rank = 4 if 'll' in suffix or 'z' in suffix else 2 if 'l' in suffix else 0
    for i in range(rank,6):
        if i%2==0 and not signed or i%2 and decimal and signed:
            continue
        if value < 1 << ((64 if i>=4 else 32)-int(i%2==0)):
            return value,T(INTEGERS[i])
    raise Unsupported('integer literal out of range')


def promoted(t):
    if t.head in SMALL:
        return T('int')
    if t.head=='char32_t':
        return T('unsigned int')
    return t


def common(left,right):
    a,b = promoted(left).head,promoted(right).head
    check(a in FLOAT+INTEGERS and b in FLOAT+INTEGERS,'numeric operands')
    if a in FLOAT or b in FLOAT:
        return T(max((x for x in (a,b) if x in FLOAT),key=FLOAT.index))
    i,j = sorted([INTEGERS.index(a),INTEGERS.index(b)])
    if j==2 and i==1:
        return T('unsigned long')  # int and long both have 32 bits on Windows.
    return T(INTEGERS[j])


def binary(op,left,right):
    if op==',':
        return right
    ptr = left.head=='*' or right.head=='*'
    if ptr:
        if op in ('==','!=','<','>','<=','>=') and (
                left==right or 'std::nullptr_t' in (left.head,right.head)):
            return T('bool')
        if op in ('+','-') and left.head=='*' and promoted(right).head in INTEGERS:
            return left
        if op=='+' and right.head=='*' and promoted(left).head in INTEGERS:
            return right
        if op=='-' and left==right:
            return T('long long')
        raise Unsupported('pointer expression')
    result = common(left,right)
    if op in ('==','!=','<','<=','>','>=','&&','||'):
        return T('bool')
    if op=='<=>':
        return T('std::partial_ordering' if result.head in FLOAT else 'std::strong_ordering')
    if op in ('%','&','|','^','<<','>>'):
        check(result.head in INTEGERS,'integral operands')
        return promoted(left) if op in ('<<','>>') else result
    check(op in ('+','-','*','/'),'unsupported binary operation')
    return result
