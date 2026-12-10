"""Usage et santé des APIs, calculés à partir des logs."""
from datetime import datetime, timedelta
from sqlalchemy import func

from models.database import db, ApiScript, LogApi, LogSocket

SLOW_MS = 2000


def _p95(values):
    if not values:
        return None
    values = sorted(values)
    return values[max(0, -(-len(values) * 95 // 100) - 1)]


def usage(hours):
    slots = 24 if hours == 24 else 28
    since = datetime.utcnow() - timedelta(hours=hours)
    scripts = ApiScript.query.order_by(ApiScript.id).all()
    calls = {s.id: [] for s in scripts}  # {api: [(statut HTTP, durée)]}

    step = timedelta(hours=hours) / slots
    series = [{'label': (since + step * i).strftime('%d/%m %H h UTC'), 'calls': 0, 'errors': 0} for i in range(slots)]
    api_series = {name: [0] * slots for name in calls}

    rows = db.session.query(LogSocket.path, LogSocket.status_code, LogSocket.response_time_ms,
                            LogSocket.timestamp).filter(
        LogSocket.timestamp >= since, LogSocket.path.like('/api/%'))
    for path, status, duration, timestamp in rows.yield_per(5000):
        name = path[5:]
        if name in calls:
            calls[name].append((status, duration or 0))
            slot = min(max(int((timestamp - since) / step), 0), slots - 1)
            series[slot]['calls'] += 1
            series[slot]['errors'] += status >= 400
            api_series[name][slot] += 1

    # Erreurs applicatives : réponse HTTP 200 qui annonce un échec
    app_errors = dict(db.session.query(LogApi.name, func.count()).filter(
        LogApi.status == 'app_error', LogApi.timestamp >= since).group_by(LogApi.name).all())

    apis = []
    all_durations, total_errors = [], 0
    for script in scripts:
        entries = calls[script.id]
        durations = [d for _, d in entries]
        errors = sum(1 for status, _ in entries if status >= 400) + app_errors.get(script.id, 0)
        rate = errors / len(entries) if entries else 0
        average = sum(durations) / len(durations) if durations else None

        if script.load_error:
            health = ('En échec', 'bad')
        elif not script.is_online:
            health = ('Hors ligne', 'off')
        elif rate >= 0.05:
            health = ('Erreurs', 'bad')
        elif average and average >= SLOW_MS:
            health = ('Lente', 'warn')
        else:
            health = ('OK', 'ok')

        apis.append(dict(id=script.id, calls=len(entries), errors=errors, rate=rate,
                         average=average, p95=_p95(durations), health=health,
                         series=api_series[script.id]))
        all_durations += durations
        total_errors += errors

    token_rows = db.session.query(LogApi.token, func.count()).filter(
        LogApi.timestamp >= since, LogApi.token.like('#%'),
        LogApi.status.in_(('success', 'app_error', 'error'))).group_by(LogApi.token).all()
    token_calls = {int(ref[1:]): count for ref, count in token_rows if ref[1:].isdigit()}

    measured = [a for a in apis if a['p95'] is not None]
    slowest = max(measured, key=lambda a: a['p95'])['id'] if measured else None

    return dict(hours=hours, apis=apis, by_api={a['id']: a for a in apis}, series=series,
                token_calls=token_calls, slowest=slowest, calls=len(all_durations), errors=total_errors,
                rate=total_errors / len(all_durations) if all_durations else 0, p95=_p95(all_durations))
