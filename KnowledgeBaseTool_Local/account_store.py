"""Account migration and permission storage for an explicitly selected SQLite DB.

No migration is performed on import. Callers are responsible for creating and
verifying a consistent backup before migrating an existing database.
"""

import json
import argparse
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from werkzeug.security import generate_password_hash


# The editor and navigation share the workbench order and permission keys.
MODULES = [
    ('知识预览', 'knowledge_base', 'kbView', '知识库', 'view create edit delete export complete'),
    ('知识预览', 'matrix', 'matrixView', '机型矩阵', 'view edit review export logs sync'),
    ('知识预览', 'product_catalog', 'productManagerView', '型号库', 'view mappings export create delete save'),
    ('知识预览', 'media', 'linkView', '多媒体', 'view edit delete export sync'),
    ('知识维护', 'new_product_entry', 'newProductEntryView', '新品录入', 'view create edit review publish retry reconcile'),
    ('知识维护', 'smart_mapping', 'smartMappingView', '智能映射', 'view run export submit archive'),
    ('知识维护', 'duplicate_check', 'kbDuplicateCheckView', '知识查重', 'view run review export incremental rebuild retry'),
    ('知识维护', 'kb_compare', 'kbCompareView', '知识对比', 'view ai_merge commit'),
    ('知识维护', 'knowledge_graph', 'knowledgeGraphView', '关系图谱', 'view edit review expire'),
    ('知识维护', 'parameter_check', 'parameterCheckView', '参数校对', 'view run review'),
    ('更新处理', 'scoring', 'scoringView', '质量评分', 'view run export sync clear criteria'),
    ('更新处理', 'governance', 'governanceView', '质量治理', 'view import delete export'),
    ('更新处理', 'activity_archive', 'activityArchiveView', '活动暂存', 'view archive restore retry'),
    ('更新处理', 'pending_records', 'pendingModificationsView', '待上线记录', 'view replace'),
    ('更新处理', 'modification_records', 'modificationsView', '修改记录', 'view manage delete export'),
    ('更新处理', 'archives', 'archiveView', '归档管理', 'view delete export'),
    ('平台维护', 'quality_control', 'controlCenterView', '管控中心', 'view edit manage import delete export'),
    ('平台维护', 'data_settings', 'dataSettingsView', '数据设置', 'view import sync index edit delete'),
]
# The same labels, scope and descriptions are returned to the permission editor.
PERMISSION_DETAILS = {
    'knowledge_base.view': ('查看', '普通业务', '浏览、筛选和打开知识详情，查看知识标签。'),
    'knowledge_base.create': ('新增', '普通业务', '新建单条知识并写入修改记录。'),
    'knowledge_base.edit': ('编辑', '普通业务', '编辑单条或批量修改知识内容、适用型号和标签。'),
    'knowledge_base.delete': ('删除', '普通业务', '将选中知识标记为删除中，完成修订前仍保留记录。'),
    'knowledge_base.export': ('导出', '普通业务', '导出筛选或勾选的知识数据。'),
    'knowledge_base.complete': ('完成修订', '高级业务', '全库生效，将新增和修改状态归位并物理删除所有删除中记录，保留修改历史。'),
    'matrix.view': ('查看', '普通业务', '查看型号与知识的关联、筛选、差异对比和统计。'),
    'matrix.edit': ('编辑', '普通业务', '切换单元格配置，批量设置已配置或未配置，形成待提交修改。'),
    'matrix.review': ('复核和提交', '高级业务', '预览差异，提交已选或全部修改，可能改变知识的适用型号。编辑还需本模块编辑。'),
    'matrix.export': ('导出', '普通业务', '导出矩阵。导出新品复核备份还要新品录入的复核和提交。'),
    'matrix.logs': ('查看提交日志', '普通业务', '查看提交批次、操作人、处理状态及逐条明细。'),
    'matrix.sync': ('单独同步矩阵', '高级业务', '从此刻库增量合并矩阵或刷新内容，子账号不能执行清空重置。'),
    'product_catalog.view': ('查看', '普通业务', '查看型号、分类、发布状态及映射检查结果。'),
    'product_catalog.mappings': ('编辑分类映射', '高级业务', '导入、调整、排序和保存机型分类映射。'),
    'product_catalog.export': ('导出', '普通业务', '导出分类汇总、型号清单和分类映射表。'),
    'product_catalog.create': ('新增型号和分类', '高级业务', '添加分类或待上线型号并保存，不能直接把新型号设为已上线。'),
    'product_catalog.delete': ('删除型号和分类', '高级业务', '移除型号或整类并保存，可能清理矩阵关联和知识适用型号，需确认影响。'),
    'product_catalog.save': ('校验并保存', '高级业务', '校验当前目录并保存，涉及新增或删除还要对应权限，不能覆盖他人已保存的新版目录。'),
    'media.view': ('查看', '普通业务', '浏览、筛选和预览素材，查看标签、重复链接及对比图矩阵。'),
    'media.edit': ('导入与编辑', '普通业务', '导入链接、批量添加、编辑标签和对比图关联，确认对比图批次。'),
    'media.delete': ('删除', '普通业务', '删除素材、批量去重或删除标签。'),
    'media.export': ('导出', '普通业务', '导出当前素材清单和对比图执行清单。'),
    'media.sync': ('单独同步多媒体', '高级业务', '从此刻库提取素材链接，更新或解除知识与素材的关联。'),
    'new_product_entry.view': ('查看', '普通业务', '查看新品工作台、发布预览和本人复核批次，查看待上线明细需待上线记录查看。'),
    'new_product_entry.create': ('新增', '普通业务', '新增待上线型号，填写型号和所属分类。'),
    'new_product_entry.edit': ('编辑', '普通业务', '修改待上线型号，创建或删除本人的复制配置批次。联动知识保存还需知识库对应新增或编辑权限。'),
    'new_product_entry.review': ('复核和提交', '高级业务', '开展候选复核、刷新、重算和应用，提交到矩阵还需机型矩阵查看及复核和提交。'),
    'new_product_entry.publish': ('正式发布', '高级业务', '确认预览后发布型号及待上线内容，也可取消和重新申请。'),
    'new_product_entry.retry': ('异常重试', '高级业务', '重试发布批次未成功送达的下游事件，不重新发布型号。'),
    'new_product_entry.reconcile': ('数据对账', '高级业务', '核对发布状态和下游结果，按服务规则更新对账状态。'),
    'smart_mapping.view': ('查看', '普通业务', '查看本账号最近的比对进度、结果和本地草稿。'),
    'smart_mapping.run': ('导入与比对', '普通业务', '读取双表文件，运行比对、检索匹配对象并计算相似度。'),
    'smart_mapping.export': ('导出', '普通业务', '下载比对模板并导出比对结果。'),
    'smart_mapping.submit': ('提交映射结果', '高级业务', '将待提交行新增或更新到知识库，分别需要知识库新增或编辑。更新需匹配当前版本。'),
    'smart_mapping.archive': ('归档本次提交', '高级业务', '归档本人本次智能映射产生的修改记录，归档后从当前记录移除。查看历史还需归档管理查看。'),
    'duplicate_check.view': ('查看', '普通业务', '查看本人查重历史、任务和索引状态。'),
    'duplicate_check.run': ('执行查重', '普通业务', '发起、扩展、重试或取消查重任务。'),
    'duplicate_check.review': ('保存结论', '普通业务', '保存查重判定，跳转知识对比还需知识对比查看。'),
    'duplicate_check.export': ('导出', '普通业务', '下载查重结果报告。'),
    'duplicate_check.incremental': ('增量同步索引', '高级业务', '同步新增或变更知识到查重索引。'),
    'duplicate_check.rebuild': ('重建全部索引', '高级业务', '检查全部知识并重建索引，可复用已有向量缓存。'),
    'duplicate_check.retry': ('重试索引失败项', '高级业务', '只处理失败或待处理的索引项。'),
    'kb_compare.view': ('查看', '普通业务', '输入编号或导入编号文件，对比指定知识的内容和字段差异。'),
    'kb_compare.ai_merge': ('生成 AI 草稿', '普通业务', '调用模型生成合并建议，生成阶段不会写入正式库。'),
    'kb_compare.commit': ('提交到修改记录', '高级业务', '保存选中的主知识字段并写入修改记录，需知识库编辑，勾选删除建议还需知识库删除。'),
    'knowledge_graph.view': ('查看', '普通业务', '查看关系、主题、候选批次、关联知识及预览结果。'),
    'knowledge_graph.edit': ('编辑关系与主题', '普通业务', '修改主题归属、生成候选、修订关系和回滚候选批次，正文修订另需知识库编辑。'),
    'knowledge_graph.review': ('复核关系', '普通业务', '确认或驳回待复核的知识关系。'),
    'knowledge_graph.expire': ('清理过期候选', '高级业务', '将已失效的候选关系标为过期，不删除知识正文。'),
    'parameter_check.view': ('查看', '普通业务', '校对概览、历史结果和型号别名绑定。'),
    'parameter_check.run': ('同步参数与校对', '高级业务', '同步参数快照、刷新别名并执行校对或智能特征扫描。'),
    'parameter_check.review': ('复核', '普通业务', '采纳、修正、标记误报或判定别名绑定。'),
    'scoring.view': ('查看', '普通业务', '浏览评分明细、筛选和抽样。'),
    'scoring.run': ('执行评分', '普通业务', '发起或暂停批量评分、执行评估及保存人工评分。'),
    'scoring.export': ('导出', '普通业务', '导出评分结果。'),
    'scoring.sync': ('单独同步评分', '高级业务', '将此刻库同步至评分表，更新评分关联快照。'),
    'scoring.clear': ('清空评分缓存', '高级业务', '核对缓存数量并确认后清理共享评分缓存。'),
    'scoring.criteria': ('评分标准配置', '高级业务', '查看并保存全局评分标准提示词，影响后续评分，不含模型接口和密钥。'),
    'governance.view': ('查看', '普通业务', '按月份和指标查看召回数据与关联评分。'),
    'governance.import': ('导入', '高级业务', '下载模板，导入按月整理的召回数据。'),
    'governance.delete': ('删除', '高级业务', '删除选中召回记录或当前整月数据。'),
    'governance.export': ('导出', '普通业务', '导出筛选后的质量治理数据。'),
    'activity_archive.view': ('查看', '普通业务', '查看活动批次、状态、数量和异常信息。'),
    'activity_archive.archive': ('暂存并下架', '高级业务', '先到知识库选择内容，需知识库查看。保存正文及标签快照后从主库物理移除。'),
    'activity_archive.restore': ('恢复编辑', '高级业务', '将批次内容和标签恢复到主库并标为修改中，可重试恢复失败的批次。'),
    'activity_archive.retry': ('重试暂存', '高级业务', '核对异常批次快照后继续下架和补写日志。'),
    'pending_records.view': ('查看', '普通业务', '按编号、来源、型号等筛选待上线内容，查看变动前后信息。'),
    'pending_records.replace': ('替换待上线内容', '高级业务', '修改待上线知识的问题和答案，保留其余字段及型号绑定。不能替换矩阵关联流水，也不直接上线。'),
    'modification_records.view': ('查看', '普通业务', '筛选当前修改记录，查看操作人、来源和修改前后内容。'),
    'modification_records.manage': ('创建归档', '高级业务', '预览并归档勾选记录或当前待归档结果，移出当前列表。归档管理页的新建也使用本权限。'),
    'modification_records.delete': ('删除', '高级业务', '删除选中的当前修改记录，不等同于删除知识正文。'),
    'modification_records.export': ('导出', '普通业务', '导出原始记录或智能合并结果。'),
    'archives.view': ('查看', '普通业务', '搜索归档批次、查看详情和批次内记录。'),
    'archives.delete': ('永久删除批次', '高级业务', '永久删除所选批次及其归档明细。'),
    'archives.export': ('导出', '普通业务', '下载批次或归档记录文件。'),
    'quality_control.view': ('查看', '普通业务', '查看质量任务池、原始问题和任务明细。'),
    'quality_control.edit': ('处理任务', '普通业务', '完成、忽略、更新或批量处理任务，不包含直接修改知识正文。'),
    'quality_control.manage': ('管理任务池', '高级业务', '新建、调整、扫描和聚合任务池及原始问题。'),
    'quality_control.import': ('导入', '高级业务', '导入外部检测文件，追加问题标签和任务。'),
    'quality_control.delete': ('删除任务池', '高级业务', '删除指定任务池。'),
    'quality_control.export': ('导出', '普通业务', '导出质量任务清单。'),
    'data_settings.view': ('查看', '普通业务', '下载知识库模板、查看标签及关联数量、配置显示列。'),
    'data_settings.import': ('导入数据（批量新增）', '高级业务', '从本地 Excel 或 CSV 查重并批量新增，每条需要 ID，跳过已有 ID，不允许更新、覆盖或删除。'),
    'data_settings.sync': ('一键同步下游', '高级业务', '按顺序同步矩阵、多媒体和评分，失败可单步重试。查重索引与月度召回另行处理。'),
    'data_settings.index': ('增量同步索引', '高级业务', '在数据设置页同步新增或变更知识，与知识查重的增量同步执行相同任务。'),
    'data_settings.edit': ('重命名标签', '普通业务', '修改共享知识标签名称。'),
    'data_settings.delete': ('删除标签', '高级业务', '删除共享知识标签。'),
}
PERMISSIONS = {key: actions.split() for _, key, _, _, actions in MODULES}
MANAGE_CHILDREN = ('accounts', 'manage')
ACCOUNT_TABS = {tab: key + '.view' for _, key, tab, _, _ in MODULES}


def _now():
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def _connect(path):
    connection = sqlite3.connect(Path(path).resolve().as_uri() + '?mode=rw', uri=True, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute('PRAGMA foreign_keys = ON')
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def migrate(path):
    """Upgrade an existing user database, preserving user IDs and hashes."""
    with _connect(path) as connection:
        connection.execute('BEGIN IMMEDIATE')
        users = connection.execute('SELECT id, username FROM user ORDER BY id').fetchall()
        owners = [row for row in users if row['username'] == 'admin']
        if len(owners) != 1:
            raise ValueError('必须存在唯一的 admin 账号')
        connection.execute('''CREATE TABLE IF NOT EXISTS account_profile (
            user_id INTEGER PRIMARY KEY REFERENCES user(id),
            role TEXT NOT NULL CHECK(role IN ('owner', 'member')),
            active INTEGER NOT NULL CHECK(active IN (0, 1)),
            session_version INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        )''')
        connection.execute('''CREATE UNIQUE INDEX IF NOT EXISTS account_single_owner
                              ON account_profile(role) WHERE role = 'owner' ''')
        connection.execute('''CREATE TABLE IF NOT EXISTS account_permission (
            user_id INTEGER NOT NULL REFERENCES account_profile(user_id),
            module TEXT NOT NULL, action TEXT NOT NULL,
            PRIMARY KEY(user_id, module, action)
        )''')
        connection.execute('''CREATE TABLE IF NOT EXISTS account_audit (
            id INTEGER PRIMARY KEY, actor_id INTEGER NOT NULL REFERENCES user(id),
            target_id INTEGER NOT NULL REFERENCES user(id), action TEXT NOT NULL,
            detail TEXT NOT NULL, created_at TEXT NOT NULL
        )''')
        now = _now()
        for row in users:
            role = 'owner' if row['id'] == owners[0]['id'] else 'member'
            connection.execute('''INSERT OR IGNORE INTO account_profile
                (user_id, role, active, created_at, updated_at) VALUES (?, ?, ?, ?, ?)''',
                (row['id'], role, int(role == 'owner'), now, now))
        owner = connection.execute(
            "SELECT user_id, active FROM account_profile WHERE role='owner'"
        ).fetchall()
        if len(owner) != 1 or owner[0]['user_id'] != owners[0]['id'] or not owner[0]['active']:
            raise ValueError('主账号角色无效，迁移已回滚')


# The create event is written in the same transaction as the new user. Historical
# users without such an event stay under the owner's exclusive control.
_ACCOUNT_ROWS = """SELECT u.id, u.username, p.role, p.active, p.session_version,
    creator.username AS created_by, parent.user_id AS creator_id, parent.role AS creator_role
    FROM user u JOIN account_profile p ON p.user_id=u.id
    LEFT JOIN account_profile parent ON parent.user_id=(
        SELECT actor_id FROM account_audit WHERE target_id=u.id AND action='create' ORDER BY id LIMIT 1)
    LEFT JOIN user creator ON creator.id=parent.user_id
    WHERE NOT EXISTS (SELECT 1 FROM account_audit a WHERE a.target_id=u.id AND a.action='delete')"""


def _grants(connection, user_id):
    return {tuple(row) for row in connection.execute(
        'SELECT module, action FROM account_permission WHERE user_id=?', (user_id,))}


def _manager(connection, actor_id):
    actor = connection.execute(_ACCOUNT_ROWS + ' AND u.id=?', (actor_id,)).fetchone()
    if actor and actor['active']:
        if actor['role'] == 'owner':
            return actor
        if actor['creator_role'] != 'member' and MANAGE_CHILDREN in _grants(connection, actor_id):
            return actor
    raise PermissionError('没有账号管理权限')


def business_permissions(grants):
    return {key: [action for action in actions if (key, action) in grants]
            for key, actions in PERMISSIONS.items() if (key, 'view') in grants}


def _target(connection, actor, target_id):
    row = connection.execute(_ACCOUNT_ROWS + ' AND u.id=?', (target_id,)).fetchone()
    if actor['role'] != 'owner' and (not row or row['role'] != 'member' or row['creator_id'] != actor['id']):
        raise PermissionError('只能管理自己创建的直属下级')
    return row


def _member(connection, actor_id, target_id):
    row = _target(connection, _manager(connection, actor_id), target_id)
    if not row or row['role'] != 'member':
        raise ValueError('子账号不存在')
    return row


def _profile(connection, row):
    result = {key: row[key] for key in ('id', 'username', 'role', 'active', 'session_version')}
    grants = _grants(connection, row['id'])
    grants.discard(('matrix', 'manage'))  # Retired grants never acquire new capabilities.
    if row['creator_role'] == 'member':
        # Re-evaluate the ceiling on every request, including existing sessions.
        try:
            _manager(connection, row['creator_id'])
        except PermissionError:
            result['active'] = 0
        grants.intersection_update(_grants(connection, row['creator_id']))
        grants.discard(MANAGE_CHILDREN)
    result['permissions'] = [dict(module=m, action=a) for m, a in sorted(grants)]
    return result


def profile(path, user_id):
    with _connect(path) as connection:
        connection.execute('BEGIN')
        row = connection.execute(_ACCOUNT_ROWS + ' AND u.id=?', (user_id,)).fetchone()
        return _profile(connection, row) if row else None


def account_detail(path, actor_id, target_id):
    with _connect(path) as connection:
        connection.execute('BEGIN')
        actor = _manager(connection, actor_id)
        row = _target(connection, actor, target_id)
        if not row:
            return None
        data = _profile(connection, row)
        delegated = row['creator_role'] == 'member'
        data['can_delegate'] = actor['role'] == 'owner' and row['role'] == 'member' and not delegated
        data['available_permissions'] = business_permissions(_grants(connection, row['creator_id'])) if delegated else PERMISSIONS
        return data


def validate_schema(path):
    """Reject incomplete migrations before accepting multi-account traffic."""
    with _connect(path) as connection:
        for table, columns in {
            'account_profile': {'user_id', 'role', 'active', 'session_version', 'created_at', 'updated_at'},
            'account_permission': {'user_id', 'module', 'action'},
            'account_audit': {'id', 'actor_id', 'target_id', 'action', 'detail', 'created_at'},
        }.items():
            existing = {row['name'] for row in connection.execute('PRAGMA table_info(' + table + ')')}
            if not columns.issubset(existing):
                raise RuntimeError('账号数据库尚未完成迁移')
        owners = connection.execute('''SELECT u.username, p.active FROM account_profile p
            JOIN user u ON u.id=p.user_id WHERE p.role='owner' ''').fetchall()
        if len(owners) != 1 or owners[0]['username'] != 'admin' or not owners[0]['active']:
            raise RuntimeError('主账号状态无效')


def _owner(connection, actor_id):
    actor = connection.execute(
        "SELECT user_id FROM account_profile WHERE user_id=? AND role='owner' AND active=1",
        (actor_id,)).fetchone()
    if not actor:
        raise PermissionError('只有主账号可以管理账号')


def _expire_children(connection, actor_id):
    connection.execute("""UPDATE account_profile SET session_version=session_version+1
        WHERE role='member' AND user_id IN (
            SELECT target_id FROM account_audit WHERE action='create' AND actor_id=?)""", (actor_id,))


def _audit(connection, actor_id, target_id, action, detail):
    connection.execute('INSERT INTO account_audit(actor_id,target_id,action,detail,created_at) VALUES (?,?,?,?,?)',
                       (actor_id, target_id, action, json.dumps(detail, ensure_ascii=False), _now()))


def _member_password_hash(password):
    if not isinstance(password, str) or len(password) < 6 or not password.strip():
        raise ValueError('密码至少为 6 个字符，不能全为空格')
    return generate_password_hash(password)


def create_member(path, actor_id, username, password):
    username = str(username or '').strip()
    if not username or len(username) > 80:
        raise ValueError('用户名长度应为 1 到 80 个字符')
    password_hash = _member_password_hash(password)
    with _connect(path) as connection:
        connection.execute('BEGIN IMMEDIATE')
        _manager(connection, actor_id)
        cursor = connection.execute('INSERT INTO user(username,password_hash) VALUES (?,?)', (username, password_hash))
        user_id = cursor.lastrowid
        now = _now()
        connection.execute("INSERT INTO account_profile(user_id,role,active,created_at,updated_at) VALUES (?,'member',1,?,?)",
                           (user_id, now, now))
        _audit(connection, actor_id, user_id, 'create', {})
    return user_id


def set_permissions(path, actor_id, target_id, permissions):
    if not isinstance(permissions, list):
        raise ValueError('权限必须为列表')
    pairs = set()
    for item in permissions:
        if not isinstance(item, dict):
            raise ValueError('权限格式无效')
        module, action = item.get('module'), item.get('action')
        if (not isinstance(module, str) or not isinstance(action, str)
                or ((module, action) != MANAGE_CHILDREN and action not in PERMISSIONS.get(module, ()))):
            raise ValueError('未知模块或操作')
        pairs.add((module, action))
    with _connect(path) as connection:
        connection.execute('BEGIN IMMEDIATE')
        target = _member(connection, actor_id, target_id)
        if target['creator_role'] == 'member':
            allowed = business_permissions(_grants(connection, target['creator_id']))
            if any(action not in allowed.get(module, ()) for module, action in pairs):
                raise PermissionError('下级只能获得创建人的业务权限，不能转授账号管理权')
        if MANAGE_CHILDREN not in pairs and MANAGE_CHILDREN in _grants(connection, target_id):
            _expire_children(connection, target_id)
        connection.execute('DELETE FROM account_permission WHERE user_id=?', (target_id,))
        connection.executemany('INSERT INTO account_permission(user_id,module,action) VALUES (?,?,?)',
                               [(target_id, module, action) for module, action in sorted(pairs)])
        _audit(connection, actor_id, target_id, 'permissions', {'permissions': sorted(pairs)})


def set_active(path, actor_id, target_id, active):
    if not isinstance(active, bool):
        raise ValueError('账号状态必须为布尔值')
    with _connect(path) as connection:
        connection.execute('BEGIN IMMEDIATE')
        _member(connection, actor_id, target_id)
        if not active:
            _expire_children(connection, target_id)
        connection.execute('UPDATE account_profile SET active=?, session_version=session_version+1, updated_at=? WHERE user_id=?',
                           (int(active), _now(), target_id))
        _audit(connection, actor_id, target_id, 'activate' if active else 'deactivate', {})


def reset_password(path, actor_id, target_id, password):
    password_hash = _member_password_hash(password)
    with _connect(path) as connection:
        connection.execute('BEGIN IMMEDIATE')
        _member(connection, actor_id, target_id)
        connection.execute('UPDATE user SET password_hash=? WHERE id=?', (password_hash, target_id))
        connection.execute('UPDATE account_profile SET session_version=session_version+1, updated_at=? WHERE user_id=?',
                           (_now(), target_id))
        _audit(connection, actor_id, target_id, 'reset_password', {})


def list_accounts(path, actor_id):
    with _connect(path) as connection:
        connection.execute('BEGIN')
        actor = _manager(connection, actor_id)
        result = []
        for row in connection.execute(_ACCOUNT_ROWS + ' ORDER BY u.id'):
            if actor['role'] != 'owner' and row['creator_id'] != actor_id:
                continue
            item = {key: row[key] for key in ('id', 'username', 'role', 'active', 'created_by')}
            if row['creator_role'] == 'member':
                item['suspended'] = bool(row['active'] and not _profile(connection, row)['active'])
            result.append(item)
        return result


def delete_member(path, actor_id, target_id):
    """Remove access and listing while retaining identity for historical audits."""
    with _connect(path) as connection:
        connection.execute('BEGIN IMMEDIATE')
        _member(connection, actor_id, target_id)
        _expire_children(connection, target_id)
        connection.execute('DELETE FROM account_permission WHERE user_id=?', (target_id,))
        connection.execute('UPDATE account_profile SET active=0, session_version=session_version+1, updated_at=? WHERE user_id=?',
                           (_now(), target_id))
        _audit(connection, actor_id, target_id, 'delete', {})


def list_audit(path, actor_id):
    with _connect(path) as connection:
        _owner(connection, actor_id)
        rows = connection.execute('''SELECT a.id, actor.username AS actor, target.username AS target,
            a.action, a.detail, a.created_at FROM account_audit a
            JOIN user actor ON actor.id=a.actor_id JOIN user target ON target.id=a.target_id
            ORDER BY a.id DESC LIMIT 200''').fetchall()
        return [dict(row) for row in rows]


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Upgrade an explicitly selected account database')
    parser.add_argument('database', help='SQLite database to migrate')
    arguments = parser.parse_args()
    migrate(arguments.database)
    print('Account schema migration complete')
