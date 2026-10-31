"""Bounded pure-data Python interpreter and independent energy scheduling acceptance."""
from __future__ import annotations
import ast,copy,hashlib,json,operator,random
from .domain import AppError

class Returned(Exception):
    def __init__(self,value):self.value=value
class BreakLoop(Exception):pass
class ContinueLoop(Exception):pass

class PureProgram:
    ALLOWED=(ast.Module,ast.FunctionDef,ast.arguments,ast.arg,ast.Return,ast.Assign,ast.AugAssign,ast.Expr,ast.If,ast.For,ast.Break,ast.Continue,ast.Pass,
             ast.Name,ast.Load,ast.Store,ast.Constant,ast.List,ast.Tuple,ast.Dict,ast.Subscript,ast.Attribute,ast.Call,ast.keyword,
             ast.BinOp,ast.UnaryOp,ast.BoolOp,ast.Compare,ast.IfExp,ast.Add,ast.Sub,ast.Mult,ast.FloorDiv,ast.Mod,ast.USub,ast.UAdd,ast.Not,ast.And,ast.Or,
             ast.Eq,ast.NotEq,ast.Lt,ast.LtE,ast.Gt,ast.GtE,ast.In,ast.NotIn,ast.Is,ast.IsNot)
    OPS={ast.Add:operator.add,ast.Sub:operator.sub,ast.Mult:operator.mul,ast.FloorDiv:operator.floordiv,ast.Mod:operator.mod,
         ast.Eq:operator.eq,ast.NotEq:operator.ne,ast.Lt:operator.lt,ast.LtE:operator.le,ast.Gt:operator.gt,ast.GtE:operator.ge,ast.In:lambda a,b:a in b,ast.NotIn:lambda a,b:a not in b,ast.Is:operator.is_,ast.IsNot:operator.is_not}
    def __init__(self,source):
        if not isinstance(source,str) or len(source.encode())>14000:raise AppError('调度候选过大。')
        try:tree=ast.parse(source)
        except (SyntaxError,RecursionError,ValueError):raise AppError('调度候选语法无法解析。') from None
        if len(tree.body)!=1 or not isinstance(tree.body[0],ast.FunctionDef):raise AppError('只允许一个plan(request)函数。')
        f=tree.body[0]
        if (f.name!='plan' or f.decorator_list or f.returns or f.type_comment or [a.arg for a in f.args.args]!=['request'] or any(a.annotation for a in f.args.args)
            or f.args.posonlyargs or f.args.vararg or f.args.kwarg or f.args.kwonlyargs or f.args.defaults or f.args.kw_defaults):raise AppError('候选函数签名无效。')
        nodes=list(ast.walk(tree))
        if len(nodes)>4000:raise AppError('候选表达式过多。')
        for n in nodes:
            if not isinstance(n,self.ALLOWED):raise AppError('候选包含未允许的语句：'+type(n).__name__)
            if isinstance(n,ast.Name) and (n.id.startswith('_') or n.id in ('eval','exec','open','compile','globals','locals','__builtins__')):raise AppError('候选名称超出范围。')
            if isinstance(n,ast.Attribute) and n.attr not in ('get','append','sort','copy'):raise AppError('候选属性超出范围。')
            if isinstance(n,ast.Call):
                if n.keywords or not (isinstance(n.func,ast.Name) and n.func.id in ('range','len','min','max','sum','sorted','abs','list') or isinstance(n.func,ast.Attribute)):raise AppError('候选调用超出范围。')
            if isinstance(n,ast.Constant) and not (n.value is None or type(n.value) in (int,str,bool)):raise AppError('候选常量类型无效。')
        self.body=f.body;self.steps=0;self.env={}
    def tick(self):
        self.steps+=1
        if self.steps>150000:raise AppError('候选超出计算预算。')
    def bounded(self,value):
        if isinstance(value,(str,list,tuple,dict)) and len(value)>4096:raise AppError('候选数据超出预算。')
        if type(value) is int and abs(value)>100000000:raise AppError('候选数值超出预算。')
        return value
    def expr(self,n):
        self.tick()
        if isinstance(n,ast.Constant):return n.value
        if isinstance(n,ast.Name):return self.env[n.id]
        if isinstance(n,ast.List):return [self.expr(v) for v in n.elts]
        if isinstance(n,ast.Tuple):return tuple(self.expr(v) for v in n.elts)
        if isinstance(n,ast.Dict):return {self.expr(k):self.expr(v) for k,v in zip(n.keys,n.values)}
        if isinstance(n,ast.Subscript):return self.expr(n.value)[self.expr(n.slice)]
        if isinstance(n,ast.BinOp):
            a,b=self.expr(n.left),self.expr(n.right)
            if isinstance(n.op,ast.Mult) and (isinstance(a,(str,list,tuple)) or isinstance(b,(str,list,tuple))):raise AppError('禁止重复构造大容器。')
            return self.bounded(self.OPS[type(n.op)](a,b))
        if isinstance(n,ast.UnaryOp):
            v=self.expr(n.operand);return not v if isinstance(n.op,ast.Not) else -v if isinstance(n.op,ast.USub) else +v
        if isinstance(n,ast.BoolOp):
            value=None
            for node in n.values:
                value=self.expr(node)
                if isinstance(n.op,ast.And) and not value or isinstance(n.op,ast.Or) and value:break
            return value
        if isinstance(n,ast.Compare):
            left=self.expr(n.left)
            for op,rightnode in zip(n.ops,n.comparators):
                right=self.expr(rightnode)
                if not self.OPS[type(op)](left,right):return False
                left=right
            return True
        if isinstance(n,ast.IfExp):return self.expr(n.body if self.expr(n.test) else n.orelse)
        if isinstance(n,ast.Call):
            args=[self.expr(a) for a in n.args]
            if isinstance(n.func,ast.Name):
                name=n.func.id
                if name=='range':
                    result=range(*args)
                    if len(result)>256:raise AppError('循环范围超出预算。')
                    return result
                if name=='list':return self.bounded(list(*args))
                return self.bounded({'len':len,'min':min,'max':max,'sum':sum,'sorted':sorted,'abs':abs}[name](*args))
            obj=self.expr(n.func.value);method=n.func.attr
            if method=='get' and type(obj) is dict:return obj.get(*args)
            if method=='copy' and type(obj) in (dict,list) and not args:return obj.copy()
            if method=='append' and type(obj) is list and len(args)==1:
                if len(obj)>=4096:raise AppError('列表超出预算。')
                obj.append(args[0]);return None
            if method=='sort' and type(obj) is list and not args:obj.sort();return None
            raise AppError('调用对象类型不匹配。')
        raise AppError('候选表达式无法解释。')
    def assign(self,target,value):
        if isinstance(target,ast.Name):self.env[target.id]=self.bounded(value)
        elif isinstance(target,(ast.Tuple,ast.List)):
            if len(target.elts)!=len(value):raise AppError('候选赋值数量错误。')
            for n,v in zip(target.elts,value):self.assign(n,v)
        elif isinstance(target,ast.Subscript):self.expr(target.value)[self.expr(target.slice)]=value
        else:raise AppError('候选赋值目标不允许。')
    def statements(self,nodes):
        for n in nodes:
            self.tick()
            if isinstance(n,ast.Assign):
                value=self.expr(n.value)
                for target in n.targets:self.assign(target,value)
            elif isinstance(n,ast.AugAssign):self.assign(n.target,self.OPS[type(n.op)](self.expr(n.target),self.expr(n.value)))
            elif isinstance(n,ast.Return):raise Returned(self.expr(n.value))
            elif isinstance(n,ast.Expr):self.expr(n.value)
            elif isinstance(n,ast.If):self.statements(n.body if self.expr(n.test) else n.orelse)
            elif isinstance(n,ast.For):
                iterable=self.expr(n.iter)
                if not isinstance(iterable,(list,tuple,dict,range)) or len(iterable)>256:raise AppError('循环对象超出预算。')
                broke=False
                for value in iterable:
                    self.assign(n.target,value)
                    try:self.statements(n.body)
                    except ContinueLoop:continue
                    except BreakLoop:broke=True;break
                if not broke:self.statements(n.orelse)
            elif isinstance(n,ast.Break):raise BreakLoop()
            elif isinstance(n,ast.Continue):raise ContinueLoop()
            elif not isinstance(n,ast.Pass):raise AppError('候选语句无法解释。')
    def run(self,request):
        self.steps=0;self.env={'request':copy.deepcopy(request)}
        try:self.statements(self.body)
        except Returned as result:return result.value
        raise AppError('候选未返回调度结果。')

def validate_input(value):
    if not isinstance(value,dict) or set(value)!={'capacity','base_load','prices','quiet_slots','devices'}:raise AppError('调度输入字段无效。')
    def integer(v,lo,hi):return type(v) is int and lo<=v<=hi
    if not integer(value['capacity'],100,20000):raise AppError('总功率预算无效。')
    base=value['base_load'];prices=value['prices']
    if not isinstance(base,list) or not 1<=len(base)<=12 or not all(integer(v,0,20000) for v in base):raise AppError('基础负载无效。')
    if not isinstance(prices,list) or len(prices)!=len(base) or not all(integer(v,1,100) for v in prices):raise AppError('时段费用无效。')
    horizon=len(base)
    if not isinstance(value['quiet_slots'],list) or any(not integer(s,0,horizon-1) for s in value['quiet_slots']):raise AppError('安静时段无效。')
    devices=value['devices'];seen=set()
    if not isinstance(devices,list) or len(devices)>64:raise AppError('调度设备数量无效。')
    for d in devices:
        if not isinstance(d,dict) or set(d)!={'id','watts','duration','earliest','deadline','priority','noisy'}:raise AppError('调度设备字段无效。')
        if not isinstance(d['id'],str) or not 1<=len(d['id'])<=128 or d['id'] in seen:raise AppError('调度设备标识无效。')
        seen.add(d['id'])
        if not all(integer(d[k],lo,hi) for k,lo,hi in [('watts',1,20000),('duration',1,horizon),('earliest',0,horizon-1),('deadline',1,horizon),('priority',0,10)]) or type(d['noisy']) is not bool or d['earliest']>=d['deadline']:raise AppError('调度设备参数无效。')
    return value

def verify_schedule(request,result):
    validate_input(request)
    if not isinstance(result,dict) or set(result)!={'scheduled','deferred','slot_loads'}:raise AppError('调度输出结构错误。')
    devices={d['id']:d for d in request['devices']};seen=set();loads=list(request['base_load'])
    if not isinstance(result['scheduled'],list) or not isinstance(result['deferred'],list):raise AppError('调度输出列表错误。')
    for entry in result['scheduled']:
        if not isinstance(entry,dict) or set(entry)!={'id','start','end'}:raise AppError('调度条目字段错误。')
        did=entry['id'];d=devices.get(did)
        if not d or did in seen or type(entry['start']) is not int or type(entry['end']) is not int:raise AppError('调度设备归属无效。')
        start,end=entry['start'],entry['end'];seen.add(did)
        if not d['earliest']<=start<end<=d['deadline'] or end-start!=d['duration']:raise AppError('调度越过设备时间窗。')
        for slot in range(start,end):
            if d['noisy'] and slot in request['quiet_slots']:raise AppError('调度违反安静时段。')
            loads[slot]+=d['watts']
            if loads[slot]>request['capacity']:raise AppError('调度超出总功率预算。')
    for did in result['deferred']:
        if did not in devices or did in seen:raise AppError('延期设备重复或不存在。')
        seen.add(did)
    if seen!=set(devices) or result['slot_loads']!=loads or any(type(v) is not int for v in result['slot_loads']):raise AppError('调度遗漏设备或回算负载不符。')
    return result

def cases():
    def d(id='washer',watts=1000,duration=1,earliest=0,deadline=4,priority=5,noisy=True):return dict(id=id,watts=watts,duration=duration,earliest=earliest,deadline=deadline,priority=priority,noisy=noisy)
    base={'capacity':2200,'base_load':[200]*4,'prices':[8,2,2,6],'quiet_slots':[],'devices':[]}
    result=[]
    result.append(('empty',copy.deepcopy(base),lambda r:r['scheduled']==[]))
    x=copy.deepcopy(base);x['devices']=[d()];result.append(('cheapest-and-earliest',x,lambda r:r['scheduled']==[{'id':'washer','start':1,'end':2}]))
    x=copy.deepcopy(base);x['devices']=[d(duration=2)];x['quiet_slots']=[1];result.append(('quiet-contiguous',x,lambda r:r['scheduled']==[{'id':'washer','start':2,'end':4}]))
    x=copy.deepcopy(base);x['devices']=[d(watts=3000)];result.append(('impossible-power',x,lambda r:r['deferred']==['washer']))
    x=copy.deepcopy(base);x['devices']=[d(duration=4)];x['quiet_slots']=[2];result.append(('impossible-quiet',x,lambda r:r['deferred']==['washer']))
    x=copy.deepcopy(base);x['capacity']=1200;x['devices']=[d('low',1000,4,priority=1),d('high',1000,4,priority=9)];result.append(('priority-over-input-order',x,lambda r:r['scheduled']==[{'id':'high','start':0,'end':4}] and r['deferred']==['low']))
    x=copy.deepcopy(base);x['devices']=[d('b',700,1,priority=5),d('a',700,1,priority=5)];result.append(('deterministic-id-tie',x,lambda r:[e['id'] for e in r['scheduled']]==['a','b']))
    x=copy.deepcopy(base);x['devices']=[d('late',1000,1,earliest=3)];result.append(('earliest-bound',x,lambda r:r['scheduled']==[{'id':'late','start':3,'end':4}]))
    rng=random.Random(271027)
    for index in range(32):
        x=copy.deepcopy(base);x['capacity']=rng.choice([1200,2200,3600]);x['base_load']=[rng.randrange(100,700) for _ in range(4)];x['quiet_slots']=[rng.randrange(4)] if index%2 else []
        x['devices']=[d('d'+str(j),rng.choice([300,700,1000,1800]),rng.choice([1,2,3]),priority=rng.randrange(10),noisy=bool(j%2)) for j in range(rng.randrange(1,8))]
        result.append(('feasibility-'+str(index),x,lambda r:True))
    return result

def accept_energy(source):
    program=PureProgram(source);reports=[]
    for name,value,assertion in cases():
        original=copy.deepcopy(value)
        try:
            result=verify_schedule(value,program.run(value))
            if value!=original or not assertion(result) or program.run(value)!=result:raise AppError('目标行为或确定性不符。')
            reports.append({'name':name,'passed':True})
        except Exception as exc:raise AppError('独立验收未通过：'+name+'；'+(str(exc) if isinstance(exc,AppError) else type(exc).__name__)) from None
    return {'passed':True,'test_count':len(reports),'cases':reports,'source_sha256':hashlib.sha256(source.encode()).hexdigest(),'checks':['PURE_AST_NO_EXEC_IO','POWER_AND_TIME_WINDOW','QUIET_PERIOD','PRIORITY','CHEAPEST_WINDOW','NO_OMISSION','DETERMINISTIC','32_SEEDED_FEASIBILITY_CASES']}

TASK_SPEC='''Develop policy.py containing exactly one undecorated Python function plan(request), no imports, annotations, docstrings, classes or other functions. Implement a real bounded household power scheduler.
Input: capacity integer watts; base_load integer list (1-12 slots), prices integer cost list, quiet_slots list of slot indices, devices list with unique id, watts, duration, earliest, deadline (exclusive), priority 0-10, noisy boolean. Inputs are already validated. Never mutate request.
Algorithm: process devices sorted by (-priority, deadline, id), independent of input order. For each device, examine ALL contiguous windows start>=earliest and start+duration<=deadline. Feasible only if every slot's current load+watts<=capacity, and noisy devices use no quiet_slot. Pick feasible window with minimum sum(prices[slot]*watts), breaking ties by earliest start. If no feasible window defer id. Never shorten duration or drop devices. Start slot_loads as a COPY of base_load. Update loads only for scheduled devices.
Return exactly {"scheduled":[{"id":id,"start":start,"end":start+duration},...],"deferred":[id,...],"slot_loads":[...]}. Scheduled and deferred lists follow processing order. Empty devices returns empty lists and base load copy.
Available pure-data language: assignments, indexed assignment and +=, if/else, for over range/list, break/continue, return, int/str/bool/None constants, list/tuple/dict, indexing, arithmetic + - * // %, comparisons, boolean operators, conditional expressions. Builtin calls ONLY range,len,min,max,sum,sorted,abs,list. Methods ONLY list.append(x), list.sort() with no args, dict.get(key,default), list.copy()/dict.copy(). No comprehensions, lambdas, keyword args, slicing, while, recursion, tuple/list repetition, f-strings, exceptions, imports, eval, exec, I/O or other attributes. Use a sortable list of (-priority,deadline,id,device) tuples then .sort(). For cost, accumulate via loop. For loads, request["base_load"].copy().
Only write policy.py using file write/read tools. Exact readonly ls allowed for initial listing; no other shell commands, internet, subagents or plugins. Independent acceptance tests are run by host after your completed session. Do not include tests or README. This task handles simulated devices only. Finish with the exact sentinel appended below.
'''
