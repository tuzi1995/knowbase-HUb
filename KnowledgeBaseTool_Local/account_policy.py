"""Reviewed Flask rules. A new method or path has no authorization by default."""

ROUTES = {}


def _allow(policy, method, paths):
    for path in paths.split():
        ROUTES[method, path] = policy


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
    /api/kb/check_duplicates
    /api/kb/reference-candidates
''')
_allow('maintenance', 'POST', '''
    /api/kb/complete_revision
    /api/comparison-matrix/apply
    /api/kb/activity-archives
    /api/kb/activity-archives/<batch_id>/restore
    /api/kb/compare/commit
    /api/kb/import
    /api/kb/item
    /api/kb/product_catalog
    /api/kb/product_catalog/release_intents
    /api/links/sync_kb
    /api/matrix/copy_column
    /api/matrix/sync
    /api/migrate/sqlite_to_primary_db
    /api/migrate/sqlite_to_supabase
    /api/pending-changes/<pending_id>/replace
    /api/smart_mapping/submit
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
_allow('matrix.manage', 'POST', '''
    /api/matrix/add_column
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
_allow('modification_records.delete', 'DELETE', '''
    /api/archives/<int:batch_id>
''')
_allow('modification_records.delete', 'POST', '''
    /api/kb/modifications/delete
''')
_allow('modification_records.export', 'GET', '''
    /api/archives/<int:batch_id>/export
    /api/kb/modifications/export_raw
    /api/kb/modifications/smart_merge_export
''')
_allow('modification_records.manage', 'POST', '''
    /api/archives
''')
_allow('modification_records.view', 'GET', '''
    /api/archives
    /api/archives/<int:batch_id>/records
    /api/archives/preview
    /api/archives/search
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
    /api/pending-records
''')
_allow('owner', 'DELETE', '''
    /api/kb/tags/manage/<uuid:tag_id>
    /api/links/<link_id>
    /api/links/tags/manage
    /api/ops/<kind>/<int:item_id>
    /api/quality/pools/<int:pool_id>
''')
_allow('owner', 'GET', '''
    /api/account-audit
    /api/accounts
    /api/accounts/<int:user_id>
    /api/ai/config
    /api/comparison-matrix/cell
    /api/comparison-matrix/executions
    /api/comparison-matrix/overview
    /api/governance/data
    /api/governance/months
    /api/kb/activity-archives
    /api/kb/config
    /api/kb/duplicate-check/export
    /api/kb/duplicate-check/history
    /api/kb/duplicate-check/index/status
    /api/kb/duplicate-check/status
    /api/kb/graph/catalog/<path:category>/topics
    /api/kb/graph/catalog/attention
    /api/kb/graph/catalog/candidate-batches
    /api/kb/graph/catalog/candidate-batches/<batch_id>
    /api/kb/graph/catalog/overview
    /api/kb/graph/catalog/topic-vocabulary
    /api/kb/graph/edges
    /api/kb/graph/knowledge/<wiki_id>
    /api/kb/graph/summary
    /api/kb/parameter-check/model-alias-bindings
    /api/kb/parameter-check/overview
    /api/kb/parameter-check/runs/<run_id>
    /api/kb/product_catalog/export
    /api/kb/product_catalog/export_models
    /api/kb/tags/manage
    /api/kb/template
    /api/links
    /api/links/tags/manage
    /api/matrix/submit_logs
    /api/matrix/submit_logs/<operation_id>/details
    /api/ops/<kind>
    /api/ops/<kind>/export.xlsx
    /api/ops/<kind>/template.xlsx
    /api/product_manual
    /api/proxy_image
    /api/quality/pools
    /api/quality/pools/<int:pool_id>/raw_issues
    /api/quality/tasks
    /api/quality/tasks/<int:task_id>
    /api/release-batches/<batch_id>/sync-status
    /api/scoring/cache_summary
    /api/scoring/config
    /api/scoring/data
    /api/scoring/export
    /api/scoring/prompt
    /api/smart_mapping/compare/latest
    /api/smart_mapping/compare/status
    /api/smart_mapping/embedding/config
    /api/smart_mapping/kb/search
    /api/smart_mapping/template
    /api/tags
''')
_allow('owner', 'DELETE', '/api/accounts/<int:user_id>')
_allow('owner', 'PATCH', '''
    /api/accounts/<int:user_id>
    /api/quality/pools/<int:pool_id>
    /api/quality/tasks/<int:task_id>
''')
_allow('owner', 'POST', '''
    /api/accounts
    /api/accounts/<int:user_id>/reset-password
    /api/ai/config
    /api/ai/optimize
    /api/ai/optimize_stream
    /api/ai/test_config
    /api/comparison-matrix/assets/<asset_id>/models
    /api/comparison-matrix/batches
    /api/comparison-matrix/confirm
    /api/comparison-matrix/initialize
    /api/comparison-matrix/preview
    /api/governance/delete
    /api/governance/delete_items
    /api/governance/export
    /api/governance/import
    /api/kb/activity-archives/<batch_id>/retry-archive
    /api/kb/compare/ai_merge
    /api/kb/compare/parse_ids
    /api/kb/config
    /api/kb/duplicate-check/cancel
    /api/kb/duplicate-check/complete-after-save
    /api/kb/duplicate-check/decision
    /api/kb/duplicate-check/expand
    /api/kb/duplicate-check/index/cancel
    /api/kb/duplicate-check/index/rebuild
    /api/kb/duplicate-check/retry
    /api/kb/duplicate-check/start
    /api/kb/graph/backfill/preview
    /api/kb/graph/candidates
    /api/kb/graph/candidates/expire-stale
    /api/kb/graph/catalog/candidate-batches
    /api/kb/graph/catalog/candidate-batches/<batch_id>/rollback
    /api/kb/graph/catalog/candidates/preview
    /api/kb/graph/catalog/topic-assignments
    /api/kb/graph/edges/<edge_id>/review
    /api/kb/graph/edges/<edge_id>/revise
    /api/kb/import-sync-events/<sync_id>/dispatch
    /api/kb/import/mail/latest
    /api/kb/import/preview
    /api/kb/parameter-check/candidates/<claim_id>/review
    /api/kb/parameter-check/model-alias-bindings/<binding_id>/decision
    /api/kb/parameter-check/model-alias-bindings/refresh
    /api/kb/parameter-check/runs
    /api/kb/parameter-check/snapshots/sync
    /api/kb/product_catalog/preview
    /api/kb/sync_downstream
    /api/links
    /api/links/batch
    /api/links/delete_batch
    /api/links/import
    /api/model_mappings
    /api/model_mappings/export_excel
    /api/models/<model_id>/cancel-release
    /api/models/<model_id>/release-applications
    /api/new-product-release/cancel
    /api/new-product-release/outbox/retry
    /api/new-product-release/publish
    /api/new-product-release/reapply
    /api/new-product-release/reconcile
    /api/ops/<kind>
    /api/ops/<kind>/import
    /api/ops/<kind>/reorder
    /api/pending-changes/<pending_id>/cancel
    /api/quality/import
    /api/quality/pools
    /api/quality/pools/<int:pool_id>/aggregate
    /api/quality/pools/<int:pool_id>/aggregate_all
    /api/quality/pools/<int:pool_id>/scan
    /api/quality/raw_issues/<int:raw_id>/ignore
    /api/quality/tasks/batch
    /api/quality/tasks/export
    /api/scoring/clear_cache
    /api/scoring/config
    /api/scoring/evaluate
    /api/scoring/prompt
    /api/scoring/sample
    /api/scoring/save_manual
    /api/scoring/sync
    /api/scoring/test_config
    /api/smart_mapping/archive
    /api/smart_mapping/compare/start
    /api/smart_mapping/embedding/config
    /api/smart_mapping/embedding/score
    /api/smart_mapping/embedding/test
    /api/smart_mapping/excel/parse
    /api/smart_mapping/export
    /api/smart_mapping/faq/parse
    /api/smart_mapping/kb/load
''')
_allow('owner', 'PUT', '''
    /api/kb/tags/manage/<uuid:tag_id>
    /api/links/<link_id>
    /api/links/tags/manage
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
    if policy == 'catalog':
        return any(key.endswith('.view') for key in grants)
    if policy == 'matrix_catalog':
        return bool({'matrix.view', 'new_product_entry.view'} & grants)
    data = payload if isinstance(payload, dict) else {}
    if policy == 'kb_save':
        if data.get('duplicate_check_task_id') or data.get('quality_task_id'):
            return False
        policy = 'knowledge_base.edit' if data.get('question_wiki_id') else 'knowledge_base.create'
    elif policy == 'release_save':
        if data.get('duplicate_check_task_id'):
            return False
        policy = 'new_product_entry.edit ' + ('knowledge_base.create' if data.get('is_create') is True else 'knowledge_base.edit')
    return all(key in grants and key.split('.')[0] + '.view' in grants for key in policy.split())
