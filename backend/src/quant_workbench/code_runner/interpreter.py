"""Evaluate a bounded, data-only subset of Python syntax.

User source is parsed into syntax nodes. Python bytecode and calls supplied by
the user are never created. Every operation below works on checked plain values.
This interpreter is not a sandbox for general-purpose Python.
"""

import ast
import math
import operator

RUNNER_VERSION = 'python_subset_v1'
MAX_SOURCE = 50_000
MAX_SERIES = 504
MAX_SYMBOLS = 6_000
MAX_CELLS = 100_000
MAX_STEPS = 300_000
MAX_MAGNITUDE = 10 ** 100

_ARITHMETIC = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
               ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod}
_COMPARISONS = {ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt,
                ast.LtE: operator.le, ast.Gt: operator.gt, ast.GtE: operator.ge,
                ast.Is: operator.is_, ast.IsNot: operator.is_not}
_BUILTINS = {'len', 'abs', 'round', 'sum', 'min', 'max', 'mean', 'sorted', 'range'}
_INPUT_NAMES = {'closes', 'params'}
_NODES = {
    ast.Assign, ast.Return, ast.If, ast.Constant, ast.Name, ast.Load, ast.Store,
    ast.BinOp, ast.UnaryOp, ast.UAdd, ast.USub, ast.Not, ast.BoolOp, ast.And,
    ast.Or, ast.Compare, ast.IfExp, ast.Subscript, ast.Slice, ast.Call, ast.List,
    ast.Tuple, ast.Dict, ast.ListComp, ast.DictComp, ast.comprehension,
    *_ARITHMETIC, *_COMPARISONS,
}
_SCALAR_CLASSES = {type(None), bool, str, int, float}
_SEQUENCE_CLASSES = {list, tuple, range}
_ITERABLE_CLASSES = _SEQUENCE_CLASSES | {dict}


class RunnerError(ValueError):
    """Safe, actionable user error without host paths or interpreter details."""


class OperationBudget:
    def __init__(self, steps):
        self.steps = steps

    def charge(self, count):
        self.steps -= count
        if self.steps < 0:
            raise RunnerError('计算超过操作预算，请缩小输入范围或简化表达式')


def number(value):
    if type(value) not in (int, float) or abs(value) > MAX_MAGNITUDE or not math.isfinite(value):
        raise RunnerError('数值必须为有限整数或浮点数，绝对值最多 10ⁱ⁰⁰')
    return value


def _text(value):
    if type(value) is not str or len(value) > 200:
        raise RunnerError('字符串最多 200 个字符')
    return value


def _check_closes(values):
    if type(values) not in (list, tuple) or len(values) > MAX_SERIES:
        raise RunnerError(f'每只证券最多接受 {MAX_SERIES} 个收盘价')
    for price in values:
        if number(price) <= 0:
            raise RunnerError('收盘价必须大于零')


def _check_parameters(parameters):
    if type(parameters) is not dict:
        raise RunnerError('参数必须为 JSON 对象')
    pending = [(parameters, 0)]
    visited = 0
    while pending:
        value, depth = pending.pop()
        visited += 1
        if depth > 8 or visited + len(pending) > 1000:
            raise RunnerError('参数层数或元素数量超出上限')
        if type(value) is dict and len(value) <= 100:
            for key, item in value.items():
                _text(key)
                pending.append((item, depth + 1))
        elif type(value) is list and len(value) <= 100:
            pending.extend((item, depth + 1) for item in value)
        elif type(value) in (int, float):
            number(value)
        elif type(value) is str:
            _text(value)
        elif value is not None and type(value) is not bool:
            raise RunnerError('参数只接受有限大小的 JSON 对象、数组及标量')


def _check_target(target):
    if not isinstance(target, ast.Name) or target.id in _BUILTINS | _INPUT_NAMES:
        raise RunnerError('变量赋值只支持单个自定义名称')


def _check_nodes(tree):
    stack = [(statement, 1) for statement in tree.body]
    visited = 0
    has_return = False
    while stack:
        node, depth = stack.pop()
        visited += 1
        if visited > 320 or depth > 24:
            raise RunnerError('代码结构超出 320 个语法节点或 24 层嵌套')
        if type(node) not in _NODES:
            raise RunnerError(f'第 {getattr(node, "lineno", 1)} 行使用了不支持的语法 {type(node).__name__}')
        if isinstance(node, ast.Return):
            has_return = True
        if isinstance(node, ast.Name) and (node.id.startswith('_') or len(node.id) > 40):
            raise RunnerError('变量名不能以下划线开头，长度最多 40 个字符')
        if isinstance(node, ast.Assign):
            if len(node.targets) != 1:
                raise RunnerError('变量赋值只支持单个自定义名称')
            _check_target(node.targets[0])
        if isinstance(node, ast.Call) and (
            not isinstance(node.func, ast.Name) or node.func.id not in _BUILTINS or node.keywords
        ):
            raise RunnerError('只允许调用数学和统计白名单函数，并使用位置参数')
        if isinstance(node, ast.Constant):
            if type(node.value) not in _SCALAR_CLASSES:
                raise RunnerError('常量仅支持数字、布尔值、字符串和 None')
            if type(node.value) in (int, float):
                number(node.value)
            if type(node.value) is str:
                _text(node.value)
        if isinstance(node, (ast.ListComp, ast.DictComp)):
            if len(node.generators) != 1 or node.generators[0].is_async:
                raise RunnerError('每个推导式只支持一个同步 for 子句')
            _check_target(node.generators[0].target)
        if isinstance(node, ast.Dict) and any(key is None for key in node.keys):
            raise RunnerError('字典不支持解包')
        stack.extend((child, depth + 1) for child in ast.iter_child_nodes(node))
    if not has_return:
        raise RunnerError('入口函数至少需要一个 return')


class Program:
    """Validated reusable factor or strategy program."""

    def __init__(self, source, kind):
        if kind not in ('factor', 'strategy'):
            raise RunnerError('未知 Python 研究类型')
        if not isinstance(source, str) or not source.strip() or len(source) > MAX_SOURCE:
            raise RunnerError(f'代码不能为空且最多 {MAX_SOURCE} 个字符')
        try:
            module = ast.parse(source, mode='exec')
        except (ValueError, SyntaxError, RecursionError) as error:
            line = getattr(error, 'lineno', None) or 1
            raise RunnerError(f'第 {line} 行 Python 语法无效') from None
        if len(module.body) != 1 or not isinstance(module.body[0], ast.FunctionDef):
            raise RunnerError(f'代码只允许一个入口 def {kind}(closes, params):')
        function = module.body[0]
        args = function.args
        if (function.name != kind or function.decorator_list or function.returns
                or getattr(function, 'type_params', None)
                or [arg.arg for arg in args.args] != ['closes', 'params']
                or any(arg.annotation for arg in args.args)
                or args.posonlyargs or args.vararg or args.kwonlyargs or args.kwarg or args.defaults):
            raise RunnerError(f'入口必须是 def {kind}(closes, params):')
        if len(function.body) > 1 and isinstance(function.body[0], ast.Expr):
            doc = function.body[0].value
            if isinstance(doc, ast.Constant) and isinstance(doc.value, str):
                function.body = function.body[1:]
        _check_nodes(function)
        self._kind = kind
        self._body = function.body

    def execute(self, closes, params, *, budget=None):
        _check_parameters(params)
        if self._kind == 'factor':
            _check_closes(closes)
        else:
            if type(closes) is not dict or len(closes) > MAX_SYMBOLS:
                raise RunnerError(f'策略输入必须为证券与收盘价数组组成的对象，最多 {MAX_SYMBOLS} 只证券')
            for symbol, series in closes.items():
                _text(symbol)
                if type(series) not in (list, tuple):
                    raise RunnerError('收盘价序列必须为数组')
            if sum(map(len, closes.values())) > MAX_CELLS:
                raise RunnerError(f'每次策略计算最多接收 {MAX_CELLS} 条收盘价')
            for series in closes.values():
                _check_closes(series)
        runtime = _Runtime(budget)
        try:
            returned, value = runtime.block(self._body, {'closes': closes, 'params': params})
        except (ArithmeticError, LookupError, TypeError):
            raise RunnerError('表达式运算失败，请检查零除、下标和输入类型') from None
        if not returned:
            raise RunnerError('计算结束时需要 return')
        if self._kind == 'factor':
            return None if value is None else number(value)
        if type(value) is not dict or value.keys() - closes.keys():
            raise RunnerError('策略须返回当前股票池中的证券与目标权重组成的字典')
        if any(not 0 <= number(weight) <= 1 for weight in value.values()) or math.fsum(value.values()) > 1 + 1e-12:
            raise RunnerError('策略目标权重必须介于 0 和 1 之间，总和不能超过 1')
        return value


def _integer(value):
    if type(value) is not int:
        raise RunnerError('此处需要整数')
    return value


def _sequence(value):
    if type(value) not in _ITERABLE_CLASSES:
        raise RunnerError('此处需要列表、元组、range 或字典')
    return value


def _sort_value(value):
    if type(value) in (int, float, str):
        return value
    if type(value) is tuple and len(value) <= 8 and all(type(x) in (int, float, str) for x in value):
        return value
    raise RunnerError('排序支持数字、字符串及至多 8 项标量构成的元组')


class _Runtime:
    def __init__(self, shared_budget):
        self.budget = OperationBudget(MAX_STEPS)
        self.shared_budget = shared_budget

    def charge(self, count=1):
        self.budget.charge(count)
        if self.shared_budget is not None:
            self.shared_budget.charge(count)

    def block(self, statements, scope):
        for node in statements:
            self.charge()
            if isinstance(node, ast.Return):
                return True, self.expression(node.value, scope) if node.value is not None else None
            if isinstance(node, ast.Assign):
                scope[node.targets[0].id] = self.expression(node.value, scope)
            if isinstance(node, ast.If):
                branch = node.body if self.expression(node.test, scope) else node.orelse
                returned, value = self.block(branch, scope)
                if returned:
                    return returned, value
        return False, None

    def expression(self, node, scope):
        self.charge()
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.Name):
            if node.id not in scope:
                raise RunnerError(f'第 {node.lineno} 行引用了未赋值的变量')
            return scope[node.id]
        if isinstance(node, ast.BinOp):
            left = number(self.expression(node.left, scope))
            right = number(self.expression(node.right, scope))
            return number(_ARITHMETIC[type(node.op)](left, right))
        if isinstance(node, ast.UnaryOp):
            value = self.expression(node.operand, scope)
            if isinstance(node.op, ast.Not):
                return not value
            return number(value) if isinstance(node.op, ast.UAdd) else -number(value)
        if isinstance(node, ast.BoolOp):
            value = self.expression(node.values[0], scope)
            for item in node.values[1:]:
                if bool(value) == isinstance(node.op, ast.Or):
                    break
                value = self.expression(item, scope)
            return value
        if isinstance(node, ast.Compare):
            return self.compare(node, scope)
        if isinstance(node, ast.IfExp):
            branch = node.body if self.expression(node.test, scope) else node.orelse
            return self.expression(branch, scope)
        if isinstance(node, ast.Call):
            return self.call(node.func.id, [self.expression(arg, scope) for arg in node.args])
        if isinstance(node, ast.Subscript):
            return self.subscript(node, scope)
        if isinstance(node, ast.Dict):
            return {_text(self.expression(key, scope)): self.expression(value, scope)
                    for key, value in zip(node.keys, node.values)}
        if isinstance(node, (ast.List, ast.Tuple)):
            values = [self.expression(value, scope) for value in node.elts]
            return tuple(values) if isinstance(node, ast.Tuple) else values
        if isinstance(node, (ast.ListComp, ast.DictComp)):
            return self.comprehension(node, scope)
        raise RunnerError('表达式超出支持范围')

    def compare(self, node, scope):
        left = self.expression(node.left, scope)
        for operation, comparator in zip(node.ops, node.comparators):
            right = self.expression(comparator, scope)
            if type(left) not in _SCALAR_CLASSES or type(right) not in _SCALAR_CLASSES:
                raise RunnerError('比较只支持标量')
            if isinstance(operation, (ast.Is, ast.IsNot)) and right is not None and type(right) is not bool:
                raise RunnerError('is 和 is not 只用于 None 或布尔值')
            if not _COMPARISONS[type(operation)](left, right):
                return False
            left = right
        return True

    def subscript(self, node, scope):
        value = _sequence(self.expression(node.value, scope))
        if isinstance(node.slice, ast.Slice):
            if type(value) not in _SEQUENCE_CLASSES:
                raise RunnerError('切片只支持列表、元组和 range')
            start, stop, step = (
                None if part is None else _integer(self.expression(part, scope))
                for part in (node.slice.lower, node.slice.upper, node.slice.step)
            )
            index = slice(start, stop, step)
            if step == 0:
                raise RunnerError('切片步长不能为零')
            self.charge(len(range(*index.indices(len(value)))))
            return value[index]
        key = self.expression(node.slice, scope)
        return value[_text(key) if type(value) is dict else _integer(key)]

    def comprehension(self, node, scope):
        generator = node.generators[0]
        values = _sequence(self.expression(generator.iter, scope))
        self.charge(len(values))
        local = dict(scope)
        is_list = isinstance(node, ast.ListComp)
        result = [] if is_list else {}
        for item in values:
            local[generator.target.id] = item
            if not all(self.expression(test, local) for test in generator.ifs):
                continue
            if is_list:
                result.append(self.expression(node.elt, local))
            else:
                key = _text(self.expression(node.key, local))
                result[key] = self.expression(node.value, local)
        return result

    def call(self, name, args):
        arity = (1, 2, 3) if name == 'range' else (1, 2) if name == 'round' else (1,)
        if len(args) not in arity:
            raise RunnerError(f'{name} 的参数数量有误')
        value = args[0]
        if name == 'abs':
            return abs(number(value))
        if name == 'round':
            places = 0 if len(args) == 1 else _integer(args[1])
            if not -16 <= places <= 16:
                raise RunnerError('round 的精度必须介于 -16 和 16 之间')
            return number(round(number(value)) if len(args) == 1 else round(number(value), places))
        if name == 'range':
            if any(abs(_integer(arg)) > MAX_STEPS for arg in args):
                raise RunnerError('range 的参数超出上限')
            if len(args) == 3 and args[2] == 0:
                raise RunnerError('range 步长不能为零')
            values = range(*args)
            if len(values) > MAX_SYMBOLS:
                raise RunnerError('range 生成的元素数量超出上限')
            return values
        values = _sequence(value)
        if name == 'len':
            return len(values)
        self.charge(len(values))
        if name == 'sorted':
            self.charge(len(values) * len(values).bit_length())
            return sorted(values, key=_sort_value)
        if not values and name != 'sum':
            raise RunnerError(f'{name} 需要至少一个元素')
        if name == 'max':
            return max(map(number, values))
        if name == 'min':
            return min(map(number, values))
        total = math.fsum(map(number, values))
        return number(total / len(values) if name == 'mean' else total)
