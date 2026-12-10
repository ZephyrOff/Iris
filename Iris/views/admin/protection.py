from datetime import datetime, timedelta
from flask import render_template, jsonify

from core.auth import auth_required
from core.logging import logs
from core.notifications import notify
from core.state import hub
from models.database import LogSystem
from views.admin import admin_bp
from views.formatting import seconds
from views.utils import base_context


@admin_bp.route('/banned')
@auth_required(required_roles=['admin'])
def banned_ips():
    protect = hub().protect
    banned = []
    if protect:
        now = datetime.now().timestamp()
        for ip, ts in protect.active_bans().items():
            left = max(0, int(ts + protect.ban_time - now))
            banned.append({'ip': ip,
                           'start': datetime.fromtimestamp(ts).strftime('%H:%M:%S'),
                           'end': datetime.fromtimestamp(ts + protect.ban_time).strftime('%H:%M:%S'),
                           'left': seconds(left) if left < 60 else f'{-(-left // 60)} min',
                           'percent': round(100 * left / protect.ban_time) if protect.ban_time else 0})

    bans = LogSystem.query.filter(LogSystem.message.like('IP % bannie pour %'))
    week_bans = bans.filter(LogSystem.timestamp >= datetime.utcnow() - timedelta(days=7)).count()
    history = LogSystem.query.filter(
        LogSystem.message.like('IP % bannie pour %') | LogSystem.message.like('IP % dé-bannie %')
        | LogSystem.message.like('IP % refusée %')
    ).order_by(LogSystem.timestamp.desc()).limit(15).all()

    return render_template('admin/partials/banned_ips.html', banned_ips=banned, protection=protect,
                           week_bans=week_bans, history=history, **base_context())


@admin_bp.route('/unban/<ip>', methods=['POST'])
@auth_required(required_roles=['admin'])
def unban_ip(ip):
    if hub().protect and hub().protect.unban(ip):
        notify(f'IP {ip} a été dé-bannie.')
        logs(f'IP {ip} dé-bannie par un administrateur.', status='info', component='system')
    else:
        notify(f"L'IP {ip} n'a pas été trouvée dans la liste des bannis.", 'error')
    return jsonify(success=True)
