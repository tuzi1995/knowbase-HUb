"""Reviewed Flask rules. A new method or path has no authorization by default."""

ROUTES = {}


def _allow(policy, method, paths):
    for path in paths.split():
        ROUTES[method, path] = policy


_allow('knowledge_base.complete', 'POST', '/api/kb/complete_revision')
_allow('activity_archive.archive knowledge_base.view', 'POST', '/api/kb/activity-archives')
_allow('activity_archive.restore', 'POST', '/api/kb/activity-archives/<batch_id>/restore')
_allow('compare_commit', 'POST', '/api/kb/compare/commit')
_allow('catalog_write', 'POST', '/api/kb/product_catalog')
_allow('media.sync', 'POST', '/api/links/sync_kb')
_allow('matrix.sync', 'POST', '/api/matrix/sync')
_allow('pending_records.replace', 'POST', '/api/pending-changes/<pending_id>/replace')
_allow('mapping_submit', 'POST', '/api/smart_mapping/submit')
_allow('archive_preview', 'GET', '/api/archives/preview')
_allow('index_status', 'GET', '/api/kb/duplicate-check/index/status')
_allow('matrix.logs', 'GET', '/api/matrix/submit_logs')
_allow('matrix.logs', 'GET', '/api/matrix/submit_logs/<operation_id>/details')
_allow('scoring.criteria', 'GET', '/api/scoring/prompt')
_allow('activity_archive.retry', 'POST', '/api/kb/activity-archives/<batch_id>/retry-archive')
_allow('index_cancel', 'POST', '/api/kb/duplicate-check/index/cancel')
_allow('index_start', 'POST', '/api/kb/duplicate-check/index/rebuild')
_allow('knowledge_graph.expire', 'POST', '/api/kb/graph/candidates/expire-stale')
_allow('catalog_write', 'POST', '/api/kb/product_catalog/preview')
_allow('new_product_entry.retry', 'POST', '/api/new-product-release/outbox/retry')
_allow('new_product_entry.reconcile', 'POST', '/api/new-product-release/reconcile')
_allow('scoring.clear', 'GET', '/api/scoring/cache_summary')
_allow('scoring.clear', 'POST', '/api/scoring/clear_cache')
_allow('scoring.criteria', 'POST', '/api/scoring/prompt')
_allow('scoring.sync', 'POST', '/api/scoring/sync')
_allow('smart_mapping.archive', 'POST', '/api/smart_mapping/archive')
_allow('catalog', 'GET', '''
    /api/kb/product_catalog
    /api/kb/product_catalog/release_intents
    /api/model_mappings
''')
_allow('kb_save', 'POST', '''
    /api/kb/update
''')
_allow('knowledge_base.delete', 'POST', '''
    /api/kb/delete
''')
_allow('knowledge_base.edit', 'POST', '''
    /api/kb/batch-update
''')
_allow('knowledge_base.export', 'GET', '''
    /api/kb/export
''')
_allow('knowledge_base.export', 'POST', '''
    /api/kb/export
''')
_allow('knowledge_base.view', 'GET', '''
    /api/kb/data
    /api/kb/data_v2
    /api/kb/item
    /api/kb/item/tags
    /api/kb/tags
    /api/kb/template-reference
''')
_allow('knowledge_base.view', 'POST', '''
    /api/kb/reference-candidates
''')
_allow('maintenance', 'POST', '''
    /api/comparison-matrix/apply
    /api/kb/item
    /api/kb/product_catalog/release_intents
    /api/matrix/copy_column
    /api/migrate/sqlite_to_primary_db
    /api/migrate/sqlite_to_supabase
''')
_allow('maintenance', 'PUT', '''
    /api/kb/item/tags
''')
_allow('matrix.edit', 'POST', '''
    /api/matrix/batch_update
    /api/matrix/update
''')
_allow('matrix.export', 'GET', '''
    /api/matrix/export
''')
_allow('matrix.review', 'POST', '''
    /api/matrix/mismatch_changes
    /api/matrix/submit_changes
''')
_allow('matrix.view', 'GET', '''
    /api/matrix/categories
    /api/matrix/data
    /api/matrix/stats
''')
_allow('matrix.view', 'POST', '''
    /api/matrix/mark_total
''')
_allow('matrix_catalog', 'GET', '''
    /api/matrix/products
''')
_allow('modification_records.delete', 'POST', '''
    /api/kb/modifications/delete
''')
_allow('modification_records.export', 'GET', '''
    /api/kb/modifications/export_raw
    /api/kb/modifications/smart_merge_export
''')
_allow('modification_records.manage', 'POST', '''
    /api/archives
''')
_allow('modification_records.view', 'GET', '''
    /api/kb/<wiki_id>/modification-status
    /api/kb/modifications
    /api/modification-records
''')
_allow('new_product_entry.create', 'POST', '''
    /api/models
    /api/new-products
''')
_allow('new_product_entry.edit', 'DELETE', '''
    /api/matrix/clone-review/<batch_id>
''')
_allow('new_product_entry.edit', 'PATCH', '''
    /api/models/<model_id>
''')
_allow('new_product_entry.edit', 'POST', '''
    /api/matrix/clone_config
''')
_allow('new_product_entry.publish', 'POST', '''
    /api/models/<model_id>/release
    /api/new-product-release/models/<model_id>/cancel
    /api/new-product-release/models/<model_id>/publish
    /api/new-product-release/models/<model_id>/reapply
''')
_allow('new_product_entry.review', 'POST', '''
    /api/matrix/clone-review/<batch_id>/apply
    /api/matrix/clone-review/<batch_id>/complete
    /api/matrix/clone-review/<batch_id>/refresh-stale
    /api/matrix/clone-review/<batch_id>/reparse-rules
    /api/matrix/clone-review/<batch_id>/rewrite-difference
    /api/matrix/clone-review/<batch_id>/scan
    /api/matrix/clone-review/items/<item_id>/decision
    /api/matrix/clone-review/items/<item_id>/manual-candidate
    /api/matrix/clone-review/items/<item_id>/refresh
''')
_allow('new_product_entry.review matrix.export', 'GET', '''
    /api/matrix/clone-review/<batch_id>/export.xlsx
''')
_allow('new_product_entry.view', 'GET', '''
    /api/matrix/clone-review-batches
    /api/matrix/clone-review/<batch_id>
    /api/matrix/clone_config/progress/<operation_id>
    /api/models
    /api/models/<model_id>/release-preview
    /api/new-product-release/capabilities
    /api/new-product-release/models/<model_id>/preview
    /api/new-product-release/workspace
''')
_allow('new_product_entry.view', 'POST', '''
    /api/matrix/clone_config/preview
''')
_allow('new_product_entry.view knowledge_base.view', 'GET', '''
    /api/kb/<kb_id>/pending-chain
''')
_allow('new_product_entry.view modification_records.view', 'GET', '''
    /api/kb/pending-activity
''')
_allow('product_catalog.mappings', 'POST', '''
    /api/model_mappings
''')
_allow('product_catalog.export', 'GET', '''
    /api/kb/product_catalog/export
    /api/kb/product_catalog/export_models
''')
_allow('product_catalog.export', 'POST', '''
    /api/model_mappings/export_excel
''')
_allow('media.view', 'GET', '''
    /api/links
    /api/tags
    /api/links/tags/manage
    /api/comparison-matrix/cell
    /api/comparison-matrix/overview
''')
_allow('media.edit', 'POST', '''
    /api/links
    /api/links/batch
    /api/comparison-matrix/assets/<asset_id>/models
    /api/comparison-matrix/batches
    /api/comparison-matrix/confirm
''')
_allow('media.edit', 'PUT', '''
    /api/links/<link_id>
    /api/links/tags/manage
''')
_allow('media.delete', 'DELETE', '''
    /api/links/<link_id>
    /api/links/tags/manage
''')
_allow('media.delete', 'POST', '''
    /api/links/delete_batch
''')
_allow('media.export', 'GET', '''
    /api/comparison-matrix/executions
''')
_allow('smart_mapping.view', 'GET', '''
    /api/smart_mapping/compare/latest
    /api/smart_mapping/compare/status
''')
_allow('smart_mapping.run', 'GET', '''
    /api/smart_mapping/kb/search
''')
_allow('smart_mapping.run', 'POST', '''
    /api/smart_mapping/compare/start
    /api/smart_mapping/embedding/score
    /api/smart_mapping/excel/parse
    /api/smart_mapping/faq/parse
    /api/smart_mapping/kb/load
''')
_allow('smart_mapping.export', 'GET', '''
    /api/smart_mapping/template
''')
_allow('smart_mapping.export', 'POST', '''
    /api/smart_mapping/export
''')
_allow('duplicate_check.view', 'GET', '''
    /api/kb/duplicate-check/history
    /api/kb/duplicate-check/status
''')
_allow('duplicate_check.export', 'GET', '''
    /api/kb/duplicate-check/export
''')
_allow('duplicate_check.run', 'POST', '''
    /api/kb/duplicate-check/start
    /api/kb/duplicate-check/retry
    /api/kb/duplicate-check/expand
    /api/kb/duplicate-check/cancel
''')
_allow('duplicate_check.review', 'POST', '''
    /api/kb/duplicate-check/decision
''')
_allow('kb_compare.view', 'GET', '''
    /api/kb/compare/rows
''')
_allow('kb_compare.view', 'POST', '''
    /api/kb/compare/parse_ids
''')
_allow('kb_compare.ai_merge', 'POST', '''
    /api/kb/compare/ai_merge
''')
_allow('knowledge_graph.view', 'GET', '''
    /api/kb/graph/catalog/<path:category>/topics
    /api/kb/graph/catalog/attention
    /api/kb/graph/catalog/candidate-batches
    /api/kb/graph/catalog/candidate-batches/<batch_id>
    /api/kb/graph/catalog/overview
    /api/kb/graph/catalog/topic-vocabulary
    /api/kb/graph/edges
    /api/kb/graph/knowledge/<wiki_id>
    /api/kb/graph/summary
''')
_allow('knowledge_graph.view', 'POST', '''
    /api/kb/graph/backfill/preview
    /api/kb/graph/catalog/candidates/preview
''')
_allow('knowledge_graph.edit', 'POST', '''
    /api/kb/graph/candidates
    /api/kb/graph/catalog/candidate-batches
    /api/kb/graph/catalog/candidate-batches/<batch_id>/rollback
    /api/kb/graph/catalog/topic-assignments
    /api/kb/graph/edges/<edge_id>/revise
''')
_allow('knowledge_graph.review', 'POST', '''
    /api/kb/graph/edges/<edge_id>/review
''')
_allow('parameter_check.view', 'GET', '''
    /api/kb/parameter-check/model-alias-bindings
    /api/kb/parameter-check/overview
    /api/kb/parameter-check/runs/<run_id>
''')
_allow('parameter_check.review', 'POST', '''
    /api/kb/parameter-check/candidates/<claim_id>/review
    /api/kb/parameter-check/model-alias-bindings/<binding_id>/decision
''')
_allow('parameter_check.run', 'POST', '''
    /api/kb/parameter-check/runs
    /api/kb/parameter-check/snapshots/sync
    /api/kb/parameter-check/model-alias-bindings/refresh
''')
_allow('scoring.view', 'GET', '''
    /api/scoring/data
''')
_allow('scoring.view', 'POST', '''
    /api/scoring/sample
''')
_allow('scoring.run', 'POST', '''
    /api/scoring/evaluate
    /api/scoring/save_manual
''')
_allow('scoring.export', 'GET', '''
    /api/scoring/export
''')
_allow('governance.view', 'GET', '''
    /api/governance/data
    /api/governance/months
''')
_allow('governance.import', 'POST', '''
    /api/governance/import
''')
_allow('governance.delete', 'POST', '''
    /api/governance/delete
    /api/governance/delete_items
''')
_allow('governance.export', 'POST', '''
    /api/governance/export
''')
_allow('activity_archive.view', 'GET', '''
    /api/kb/activity-archives
''')
_allow('pending_records.view', 'GET', '''
    /api/pending-records
''')
_allow('archives.view', 'GET', '''
    /api/archives
    /api/archives/<int:batch_id>/records
    /api/archives/search
''')
_allow('archives.export', 'GET', '''
    /api/archives/<int:batch_id>/export
''')
_allow('archives.delete', 'DELETE', '''
    /api/archives/<int:batch_id>
''')
_allow('quality_control.view', 'GET', '''
    /api/quality/pools
    /api/quality/pools/<int:pool_id>/raw_issues
    /api/quality/tasks
    /api/quality/tasks/<int:task_id>
''')
_allow('quality_control.manage', 'POST', '''
    /api/quality/pools
    /api/quality/pools/<int:pool_id>/aggregate
    /api/quality/pools/<int:pool_id>/aggregate_all
    /api/quality/pools/<int:pool_id>/scan
''')
_allow('quality_control.manage', 'PATCH', '''
    /api/quality/pools/<int:pool_id>
''')
_allow('quality_control.delete', 'DELETE', '''
    /api/quality/pools/<int:pool_id>
''')
_allow('quality_control.edit', 'PATCH', '''
    /api/quality/tasks/<int:task_id>
''')
_allow('quality_control.edit', 'POST', '''
    /api/quality/tasks/batch
    /api/quality/raw_issues/<int:raw_id>/ignore
''')
_allow('quality_control.import', 'POST', '''
    /api/quality/import
''')
_allow('quality_control.export', 'POST', '''
    /api/quality/tasks/export
''')
_allow('data_settings.import', 'POST', '/api/kb/import')
_allow('import_preview', 'POST', '/api/kb/check_duplicates')
_allow('data_settings.sync', 'POST', '/api/kb/sync_downstream')
_allow('data_settings.view', 'GET', '''
    /api/kb/tags/manage
    /api/kb/template
''')
_allow('data_settings.edit', 'PUT', '''
    /api/kb/tags/manage/<uuid:tag_id>
''')
_allow('data_settings.delete', 'DELETE', '''
    /api/kb/tags/manage/<uuid:tag_id>
''')
_allow('owner', 'DELETE', '''
    /api/ops/<kind>/<int:item_id>
''')
_allow('owner', 'GET', '''
    /api/account-audit
    /api/ai/config
    /api/kb/config
    /api/ops/<kind>
    /api/ops/<kind>/export.xlsx
    /api/ops/<kind>/template.xlsx
    /api/product_manual
    /api/proxy_image
    /api/release-batches/<batch_id>/sync-status
    /api/scoring/config
    /api/smart_mapping/embedding/config
''')
_allow('manage_children', 'GET', '/api/accounts /api/accounts/<int:user_id>')
_allow('manage_children', 'DELETE', '/api/accounts/<int:user_id>')
_allow('manage_children', 'PATCH', '/api/accounts/<int:user_id>')
_allow('manage_children', 'POST', '/api/accounts /api/accounts/<int:user_id>/reset-password')
_allow('owner', 'POST', '''
    /api/ai/config
    /api/ai/optimize
    /api/ai/optimize_stream
    /api/ai/test_config
    /api/comparison-matrix/initialize
    /api/comparison-matrix/preview
    /api/kb/config
    /api/kb/duplicate-check/complete-after-save
    /api/kb/import-sync-events/<sync_id>/dispatch
    /api/kb/import/mail/latest
    /api/kb/import/preview
    /api/links/import
    /api/models/<model_id>/cancel-release
    /api/models/<model_id>/release-applications
    /api/new-product-release/cancel
    /api/new-product-release/publish
    /api/new-product-release/reapply
    /api/ops/<kind>
    /api/ops/<kind>/import
    /api/ops/<kind>/reorder
    /api/pending-changes/<pending_id>/cancel
    /api/scoring/config
    /api/scoring/test_config
    /api/smart_mapping/embedding/config
    /api/smart_mapping/embedding/test
''')
_allow('owner', 'PUT', '''
    /api/ops/<kind>/<int:item_id>
''')
_allow('public', 'GET', '''
    /
    /<path:filename>
    /api/embed/validate
    /api/status
    /platform-intro
''')
_allow('public', 'POST', '''
    /login
''')
_allow('release_save', 'POST', '''
    /api/kb/<kb_id>/changes
    /api/kb/<kb_id>/pending-changes
''')
_allow('service', 'GET', '''
    /api/internal/kb/v1/export
    /api/internal/kb/v1/snapshots/<snapshot_id>/export
    /api/internal/kb/v1/sync-events/<sync_id>
''')
_allow('service', 'POST', '''
    /api/internal/kb/v1/sync-events/<sync_id>/ack
''')
_allow('session', 'POST', '''
    /logout
''')


def permits(profile, policy, payload=None):
    if not policy or policy in {'maintenance', 'service'}:
        return False
    if policy in {'public', 'session'} or profile['role'] == 'owner':
        return True
    if policy == 'owner':
        return False
    grants = {p['module'] + '.' + p['action'] for p in profile['permissions']}
    if policy == 'manage_children':
        return 'accounts.manage' in grants
    if policy == 'import_preview':
        return 'knowledge_base.view' in grants or {'data_settings.view', 'data_settings.import'} <= grants
    if policy == 'catalog':
        return bool(grants & {'knowledge_base.view', 'matrix.view', 'new_product_entry.view',
                              'modification_records.view', 'product_catalog.view', 'smart_mapping.view',
                              'duplicate_check.view', 'kb_compare.view', 'knowledge_graph.view'})
    if policy == 'matrix_catalog':
        return bool({'matrix.view', 'new_product_entry.view'} & grants)
    data = payload if isinstance(payload, dict) else {}
    def has(key):
        return key in grants and key.split('.')[0] + '.view' in grants

    if policy == 'catalog_write':
        return any(has('product_catalog.' + action) for action in ('create', 'delete', 'save'))
    if policy == 'archive_preview':
        return has('modification_records.manage') or (bool(data.get('operation_id')) and has('smart_mapping.archive'))
    if policy == 'index_status':
        return has('duplicate_check.view') or has('data_settings.index')
    if policy == 'index_start':
        mode = data.get('mode', 'incremental')
        if mode == 'incremental':
            return has('duplicate_check.incremental') or has('data_settings.index')
        return (mode == 'full' and has('duplicate_check.rebuild')) or (mode == 'failed' and has('duplicate_check.retry'))
    if policy == 'index_cancel':
        return has('data_settings.index') or any(has('duplicate_check.' + action) for action in ('incremental', 'rebuild', 'retry'))
    if policy == 'mapping_submit':
        items = data.get('items')
        return has('smart_mapping.submit') and isinstance(items, list) and all(
            isinstance(item, dict) and has('knowledge_base.create' if str(item.get('mode') or '').strip() == 'create' else 'knowledge_base.edit')
            for item in items)
    if policy == 'compare_commit':
        return has('kb_compare.commit') and has('knowledge_base.edit') and (not data.get('delete_ids') or has('knowledge_base.delete'))
    if policy == 'matrix.sync' and data.get('mode', 'merge') not in ('merge', 'content_refresh'):
        return False
    if policy == 'kb_save':
        if data.get('duplicate_check_task_id') or data.get('quality_task_id'):
            return False
        policy = 'knowledge_base.edit' if data.get('question_wiki_id') else 'knowledge_base.create'
    elif policy == 'release_save':
        if data.get('duplicate_check_task_id'):
            return False
        policy = 'new_product_entry.edit ' + ('knowledge_base.create' if data.get('is_create') is True else 'knowledge_base.edit')
    return all(has(key) for key in policy.split())
