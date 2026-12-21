"""Run the production application on macOS and Windows with Waitress."""
import os


def main():
    from production_runtime import production_enabled
    if not production_enabled():
        raise RuntimeError('Explicit production configuration is required')
    import server
    from waitress import serve
    server.init_db()
    server._start_supabase_outbox_background_worker()
    host = os.environ['KMATRIX_BACKEND_HOST']
    ports = {int(os.environ.get('KMATRIX_BACKEND_PORT', '8085')),
             int(os.environ.get('KMATRIX_FRONTEND_PORT', '5173'))}
    serve(server.app, listen=' '.join(f'{host}:{port}' for port in sorted(ports)), threads=8)


if __name__ == '__main__':
    main()
