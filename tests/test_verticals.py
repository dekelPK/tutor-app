"""Tests for vertical (profession) config loading, the terminology helper, and
the users-table migration. Run: python -m unittest discover tests"""
import importlib
import json
import os
import sqlite3
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import verticals  # noqa: E402


class VerticalConfigTests(unittest.TestCase):
    def test_all_verticals_load_with_required_keys(self):
        ids = verticals.available()
        self.assertIn('tutor', ids)
        self.assertIn('barber', ids)
        for vid in ids:
            cfg = verticals.load(vid)
            for key in verticals.REQUIRED_KEYS:
                self.assertIn(key, cfg, f'{vid} missing {key}')
            self.assertEqual(cfg['id'], vid)
            self.assertIn('f', cfg['label'])
            self.assertIn('m', cfg['label'])

    def test_every_vertical_covers_every_term_and_feature(self):
        base = verticals.load(verticals.DEFAULT_VERTICAL)
        for vid in verticals.available():
            cfg = verticals.load(vid)
            self.assertEqual(set(cfg['terms']) - set(base['terms']), set(),
                             f'{vid} has terms the default vertical lacks')
            self.assertTrue(set(base['terms']) <= set(cfg['terms']), f'{vid} lacks terms')
            self.assertEqual(set(cfg['features']), set(base['features']), f'{vid} feature flags differ')

    def test_shared_files_are_not_verticals(self):
        self.assertNotIn('_brand', verticals.available())
        self.assertTrue(verticals.brand()['name'])

    def test_defaults_and_fields_are_well_formed(self):
        for vid in verticals.available():
            cfg = verticals.load(vid)
            self.assertGreater(cfg['defaults']['price'], 0)
            self.assertGreater(cfg['defaults']['durationMinutes'], 0)
            for f in cfg['fields']:
                self.assertTrue({'key', 'label', 'type'} <= set(f), f)


class TerminologyTests(unittest.TestCase):
    def test_tutor_terms_match_current_app(self):
        # Existing users are tutors — their wording must not change.
        self.assertEqual(verticals.t('tutor', 'client'), 'תלמיד')
        self.assertEqual(verticals.t('tutor', 'clients'), 'תלמידים')
        self.assertEqual(verticals.t('tutor', 'appointment'), 'שיעור')
        self.assertEqual(verticals.t('tutor', 'appointments'), 'שיעורים')
        self.assertEqual(verticals.t('tutor', 'calendar_event', name='נועה'), 'שיעור - נועה')
        self.assertEqual(verticals.t('tutor', 'reminder_title'), 'תזכורת: יש לך שיעור היום 📚')

    def test_barber_terms(self):
        self.assertEqual(verticals.t('barber', 'client'), 'לקוח')
        self.assertEqual(verticals.t('barber', 'appointment'), 'תור')

    def test_cosmetician_terms_features_and_fields(self):
        self.assertIn('cosmetician', verticals.available())
        self.assertEqual(verticals.t('cosmetician', 'appointment'), 'טיפול')
        self.assertEqual(verticals.t('cosmetician', 'provider', gender='f'), 'קוסמטיקאית')
        self.assertEqual(verticals.t('cosmetician', 'reminder_many', count=2), '2 טיפולים מתוכננים היום')
        self.assertTrue(verticals.has('cosmetician', 'packages'))
        self.assertFalse(verticals.has('cosmetician', 'exams'))
        self.assertEqual([f['key'] for f in verticals.fields_for('cosmetician', None)], ['skin_type', 'sensitivities'])

    def test_gendered_terms(self):
        self.assertEqual(verticals.t('barber', 'provider', gender='f'), 'ספרית')
        self.assertEqual(verticals.t('barber', 'provider', gender='m'), 'ספר')
        self.assertEqual(verticals.t('barber', 'provider', gender='x'), 'ספרית')  # unknown → default gender

    def test_placeholders(self):
        self.assertEqual(verticals.t('tutor', 'reminder_one', name='דן', time='16:00'), 'שיעור עם דן בשעה 16:00')
        self.assertEqual(verticals.t('barber', 'reminder_many', count=3), '3 תורים מתוכננים היום')

    def test_unknown_key_and_vertical(self):
        self.assertEqual(verticals.t('tutor', 'no_such_term'), 'no_such_term')
        self.assertEqual(verticals.t('no_such_vertical', 'client'), 'תלמיד')
        self.assertEqual(verticals.normalize(None), 'tutor')

    def test_terms_bound_to_a_business(self):
        bt = verticals.Terms('barber', 'm')
        self.assertEqual(bt.t('appointment'), 'תור')
        self.assertEqual(bt.g('לחצי', 'לחץ'), 'לחץ')
        self.assertFalse(bt.has('exams'))
        old = verticals.Terms(None, None)  # a pre-migration row
        self.assertEqual((old.vertical, old.gender), ('tutor', 'f'))
        self.assertEqual(old.t('calendar_event', name='דן'), 'שיעור - דן')

    def test_trial_lesson_term_and_flag(self):
        self.assertEqual(verticals.t('tutor', 'trial'), 'שיעור ניסיון')
        self.assertEqual(verticals.t('cosmetician', 'trial'), 'טיפול היכרות')
        self.assertTrue(verticals.has('tutor', 'trials'))
        self.assertFalse(verticals.has('barber', 'trials'))

    def test_feature_flags(self):
        self.assertTrue(verticals.has('tutor', 'exams'))
        self.assertFalse(verticals.has('barber', 'exams'))
        self.assertTrue(verticals.has('barber', 'packages'))
        self.assertFalse(verticals.has('tutor', 'no_such_feature'))


class CustomFieldTests(unittest.TestCase):
    def test_defaults_follow_the_vertical_until_edited(self):
        self.assertEqual(verticals.fields_for('tutor', None), [])
        self.assertEqual([f['key'] for f in verticals.fields_for('barber', None)], ['style'])
        self.assertEqual(verticals.fields_for('barber', '[]'), [])  # owner removed them all
        self.assertEqual(verticals.fields_for('barber', 'not json'), verticals.fields_for('barber', None))

    def test_normalize_sanitizes_owner_input(self):
        out = verticals.normalize_fields([
            {'label': 'גיל', 'type': 'number'}, {'label': '   '}, 'junk',
            {'key': 'style', 'label': 'סגנון'}, {'key': 'style', 'label': 'כפול', 'type': 'evil'},
            {'key': '<x>', 'label': 'א' * 100}])
        self.assertEqual([f['label'] for f in out], ['גיל', 'סגנון', 'כפול', 'א' * verticals.MAX_LABEL])
        keys = [f['key'] for f in out]
        self.assertEqual(len(set(keys)), len(keys))
        self.assertTrue(all(k.isascii() and k.replace('_', '').isalnum() for k in keys))
        self.assertEqual(out[2]['type'], 'text')
        self.assertEqual(len(verticals.normalize_fields([{'label': str(i)} for i in range(50)])), verticals.MAX_FIELDS)
        self.assertEqual(verticals.normalize_fields(None), [])


class ServiceTests(unittest.TestCase):
    def test_defaults_per_vertical(self):
        self.assertEqual(verticals.services_for('tutor', None), [])
        names = [sv['name'] for sv in verticals.services_for('cosmetician', None)]
        self.assertIn("לק ג'ל ידיים", names)
        self.assertEqual(verticals.services_for('barber', '[]'), [])
        self.assertTrue(verticals.has('barber', 'services'))
        self.assertFalse(verticals.has('tutor', 'services'))

    def test_normalize_services(self):
        out = verticals.normalize_services([
            {'name': 'לק', 'price': '100', 'durationMinutes': '60'}, {'name': ''}, {'name': 'x', 'price': 'abc'},
            {'id': 'a', 'name': 'גבות', 'price': 49.5, 'durationMinutes': 1}, {'id': 'a', 'name': 'כפול', 'price': -5, 'durationMinutes': 99999}])
        self.assertEqual([(sv['name'], sv['price'], sv['durationMinutes']) for sv in out],
                         [('לק', 100, 60), ('גבות', 49.5, 5), ('כפול', 0, 600)])
        self.assertEqual(len({sv['id'] for sv in out}), 3)

    def test_service_length_sets_the_appointment_end(self):
        import portal_core
        student = {'lessonDurationMinutes': 50}
        self.assertEqual(portal_core.lesson_interval({'time': '10:00', 'studentId': 's'}, {'s': student}), (600, 650))
        self.assertEqual(portal_core.lesson_interval({'time': '10:00', 'studentId': 's', 'unitMinutes': 20, 'durationHours': 2},
                                                     {'s': student}), (600, 640))


class PortalTests(unittest.TestCase):
    """The client portal follows the owner's vertical: wording and features."""

    def render(self, **kw):
        import portal_core
        from datetime import timedelta
        now = portal_core.now_local()
        d = lambda n: (now + timedelta(days=n)).strftime('%Y-%m-%d')
        student = {'id': 's1', 'name': 'נועה כהן'}
        lessons = [{'id': 'l1', 'studentId': 's1', 'date': d(-2), 'time': '16:00', 'topic': 'שברים', 'homework': 'עמוד 5'},
                   {'id': 'l2', 'studentId': 's1', 'date': d(1), 'time': '16:00'}]
        exams = [{'id': 'e1', 'studentId': 's1', 'date': d(2), 'subject': 'מתמטיקה'}]
        slots = [{'date': d(3), 'time': '10:00', 'maxUnits': 2}]
        return portal_core.render_portal('tok', student, lessons, [], [], [], slots, True,
                                         teacher_name='דנה', exams=exams, **kw)

    def test_tutor_portal_keeps_lessons_exams_and_homework(self):
        page = self.render()
        for text in ('השיעור הבא שלך', 'מבחן במתמטיקה', 'עמוד 5', 'לקבוע שיעור לבד', 'מה למדנו לאחרונה'):
            self.assertIn(text, page)

    def test_barber_portal_uses_its_terms_and_hides_tutor_features(self):
        page = self.render(vertical='barber', gender='m')
        for text in ('התור הבא שלך', 'לקבוע תור לבד', 'התורים הקודמים'):
            self.assertIn(text, page)
        for text in ('שיעור', 'תלמיד', 'מבחן', 'עמוד 5', 'שברים'):
            self.assertNotIn(text, page)


class SubscriptionTests(unittest.TestCase):
    def test_states(self):
        import subscription as sub
        from datetime import datetime
        now = datetime(2026, 10, 19, 12, 0)
        u = lambda **k: {'email': 'a@x.com', 'trial_ends': None, 'paid_until': None, **k}
        self.assertEqual(sub.status(u(), now=now)['state'], 'free')
        free = sub.status(u(trial_ends='2026-10-19T11:00:00'), now=now)      # joined → free plan, capped
        self.assertEqual((free['state'], free['limit']), ('limited', 2))
        self.assertFalse(sub.over_limit(u(trial_ends='x'), 1))
        self.assertTrue(sub.over_limit(u(trial_ends='x'), 2))
        self.assertFalse(sub.over_limit(u(trial_ends='x', paid_until='2026-11-01'), 50, now=now))   # paying → unlimited
        self.assertFalse(sub.over_limit(u(), 50))                                # founding user → unlimited
        self.assertEqual(sub.status(u(trial_ends='2026-10-01T00:00:00', paid_until='2026-10-19'), now=now)['state'], 'active')
        lapsed = sub.status(u(paid_until='2026-10-18'), now=now)              # paid period ended → back to the free plan
        self.assertEqual((lapsed['state'], lapsed['lapsed']), ('limited', True))
        self.assertEqual(sub.status(u(email='demo.tutor@luzi.test', trial_ends='2020-01-01T00:00:00'), now=now)['state'], 'free')
        self.assertEqual(sub.status(u(email='Boss@x.com', paid_until='2020-01-01'), 'boss@x.com', now)['state'], 'free')

    def test_payments_stack_and_months_clamp(self):
        import subscription as sub, json
        from datetime import datetime
        now = datetime(2026, 1, 31, 9, 0)
        billing, until = sub.record_payment({'paid_until': None}, {'amount': 29, 'period': 'month'}, now)
        self.assertEqual(until, '2026-02-27')  # Jan 31 + 1 month → Feb 28, minus a day
        billing, until = sub.record_payment({'paid_until': until, 'billing': billing}, {'amount': 29, 'period': 'custom', 'months': 3}, now)
        self.assertEqual(until, '2026-05-27')  # early renewal stacks on the current period
        self.assertEqual(len(json.loads(billing)), 2)
        self.assertRaises(ValueError, sub.record_payment, {}, {'amount': 29, 'period': 'custom', 'months': 0}, now)
        self.assertEqual(sub.normalize_phone('054-123 4567'), '0541234567')
        self.assertRaises(ValueError, sub.normalize_phone, '12345')


class InstagramReminderTests(unittest.TestCase):
    def test_due_only_on_the_25th_morning_once_and_not_after_done(self):
        import instagram_reminder as ig
        from datetime import datetime
        day = lambda h: datetime(2026, 10, 25, h, 45)      # the 25th
        self.assertTrue(ig.due({}, day(8)))
        self.assertFalse(ig.due({}, day(7)))               # winter run at 07:45 local waits
        self.assertFalse(ig.due({}, datetime(2026, 10, 26, 9, 0)))   # not the 25th
        self.assertFalse(ig.due({'lastReminder': '2026-10-25'}, day(9)))  # already sent today
        self.assertFalse(ig.due({'lastDone': '2026-10-15T12:00:00'}, day(8)))  # prepared ten days ago
        self.assertTrue(ig.due({'lastDone': '2026-09-20T12:00:00'}, day(8)))

    def test_claim_marks_sent_and_endpoints(self):
        import instagram_reminder as ig
        from datetime import datetime
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, 'ig.json')
            now = datetime(2026, 10, 25, 8, 45)
            self.assertTrue(ig.claim(path, now))
            self.assertFalse(ig.claim(path, now))   # the second cron run sends nothing
            self.assertEqual(ig.load(path)['lastReminder'], '2026-10-25')
            self.assertIn('lastDone', ig.mark_done(path, now))
        self.assertEqual(ig.PUSH['url'], '/?admin=instagram')


class InvoicingTests(unittest.TestCase):
    def test_normalize_is_strict(self):
        import invoicing
        self.assertEqual(invoicing.normalize(None), invoicing.DEFAULT)
        self.assertEqual(invoicing.normalize('not json'), invoicing.DEFAULT)
        n = invoicing.normalize({'enabled': 1, 'docType': 'חשבונית מס קבלה', 'siteName': '  חשבונית   ירוקה ', 'siteUrl': 'app.example.co.il/x', 'evil': 1})
        self.assertEqual(n, {'enabled': True, 'docType': 'חשבונית מס קבלה', 'siteName': 'חשבונית ירוקה', 'siteUrl': 'https://app.example.co.il/x'})
        self.assertEqual(invoicing.normalize({'docType': 'hax'})['docType'], 'קבלה')
        self.assertEqual(invoicing.normalize({'siteUrl': 'javascript:alert(1)'})['siteUrl'], '')
        self.assertEqual(invoicing.normalize({'siteUrl': 'https://a b'})['siteUrl'], '')
        self.assertEqual(len(invoicing.normalize({'siteName': 'x' * 99})['siteName']), 40)


class MigrationAndApiTests(unittest.TestCase):
    """An existing pre-migration database must come out as (female) tutors."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        db = sqlite3.connect(os.path.join(cls.tmp.name, 'tutor.db'))
        db.execute('CREATE TABLE users (id TEXT PRIMARY KEY, email TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL, name TEXT, created_at TEXT)')
        from werkzeug.security import generate_password_hash
        db.execute("INSERT INTO users VALUES ('old1', 'old@x.com', ?, 'מורה ותיקה', '2025-01-01')", [generate_password_hash('secret123')])
        db.commit()
        db.close()
        os.environ['TUTOR_APP_BASE_DIR'] = cls.tmp.name
        sys.modules.pop('flask_app', None)
        cls.app_mod = importlib.import_module('flask_app')
        cls.client = cls.app_mod.app.test_client()

    @classmethod
    def tearDownClass(cls):
        os.environ.pop('TUTOR_APP_BASE_DIR', None)
        cls.tmp.cleanup()

    def test_existing_user_defaults_to_female_tutor(self):
        db = sqlite3.connect(os.path.join(self.tmp.name, 'tutor.db'))
        row = db.execute("SELECT profession, gender FROM users WHERE id='old1'").fetchone()
        db.close()
        self.assertEqual(row, ('tutor', 'f'))
        c = self.app_mod.app.test_client()
        r = c.post('/api/auth/login', json={'email': 'old@x.com', 'password': 'secret123'})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json['profession'], 'tutor')
        self.assertEqual(r.json['gender'], 'f')
        self.assertEqual(r.json['vertical']['terms']['client'], 'תלמיד')
        me = c.get('/api/auth/me').json
        self.assertEqual(me['profession'], 'tutor')

    def test_register_with_profession_and_gender_profession_is_locked(self):
        c = self.app_mod.app.test_client()
        r = c.post('/api/auth/register', json={'email': 'barber@x.com', 'password': 'secret123', 'name': 'דני', 'profession': 'barber', 'gender': 'm', 'phone': '050-1234567'})
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.json['profession'], 'barber')
        self.assertEqual(r.json['gender'], 'm')
        self.assertFalse(r.json['vertical']['features']['exams'])
        r = c.put('/api/account', json={'profession': 'tutor', 'gender': 'f'})
        self.assertEqual((r.json['profession'], r.json['gender']), ('barber', 'f'))  # gender only
        r = c.put('/api/account', json={'profession': 'hacker', 'gender': '?'})
        self.assertEqual((r.json['profession'], r.json['gender']), ('barber', 'f'))

    def test_custom_fields_default_then_saved(self):
        c = self.app_mod.app.test_client()
        r = c.post('/api/auth/register', json={'email': 'cf@x.com', 'password': 'secret123', 'name': 'רותם', 'profession': 'barber', 'gender': 'f', 'phone': '0521234567'})
        if r.status_code == 202:
            db = sqlite3.connect(os.path.join(self.tmp.name, 'tutor.db'))
            db.execute("UPDATE users SET approved=1 WHERE email='cf@x.com'")
            db.commit()
            db.close()
            r = c.post('/api/auth/login', json={'email': 'cf@x.com', 'password': 'secret123'})
        self.assertEqual([f['key'] for f in r.json['customFields']], ['style'])
        r = c.put('/api/account', json={'customFields': [{'key': 'style', 'label': 'סגנון'}, {'label': 'אלרגיות'}]})
        self.assertEqual([f['label'] for f in r.json['customFields']], ['סגנון', 'אלרגיות'])
        r = c.put('/api/account', json={'gender': 'm'})  # saved fields stay with the business
        self.assertEqual(len(r.json['customFields']), 2)
        self.assertEqual(c.get('/api/auth/me').json['customFields'][1]['label'], 'אלרגיות')
        self.assertEqual(len(r.json['services']), 4)  # barber defaults
        r = c.put('/api/account', json={'services': [{'name': 'תספורת', 'price': 60, 'durationMinutes': 25}]})
        self.assertEqual([(sv['name'], sv['price']) for sv in r.json['services']], [('תספורת', 60)])

    def test_server_text_follows_the_owners_vertical(self):
        db = sqlite3.connect(os.path.join(self.tmp.name, 'tutor.db'))
        db.execute("INSERT INTO users (id, email, password_hash, name, profession, gender, cal_token) "
                   "VALUES ('brb', 'b2@x.com', 'x', 'יוסי', 'barber', 'm', 'caltok')")
        db.execute("INSERT INTO students (id, user_id, data) VALUES ('s9', 'brb', ?)", [json.dumps({'id': 's9', 'name': 'רון'})])
        db.execute("INSERT INTO lessons (id, user_id, studentId, date, data) VALUES ('l9', 'brb', 's9', '2030-01-01', ?)",
                   [json.dumps({'id': 'l9', 'studentId': 's9', 'date': '2030-01-01', 'time': '10:00'})])
        db.execute("INSERT INTO bookings (id, user_id, studentId, date, data) VALUES ('b9', 'brb', 's9', '2030-01-02', ?)",
                   [json.dumps({'id': 'b9', 'studentId': 's9', 'date': '2030-01-02', 'time': '11:00', 'units': 2})])
        db.commit()
        db.close()
        secret = self.app_mod.CRON_SECRET
        r = self.client.get(f'/api/push/booking-notice?token={secret}&booking_id=b9').json
        self.assertEqual(r['title'], '🗓️ בקשה חדשה לתור')
        self.assertIn('2 תורים ברצף', r['body'])
        self.assertIn('לחץ לאישור', r['body'])
        ics = self.client.get('/calendar.ics?token=caltok').get_data(as_text=True)
        self.assertIn('SUMMARY:תור - רון', ics)
        self.assertIn('X-WR-CALNAME:תורים', ics)

    def test_admin_creates_and_resets_a_demo_account(self):
        admin = self.app_mod.app.test_client()
        with admin.session_transaction() as sess:
            sess['user_id'], sess['user_email'] = 'adm', self.app_mod.ADMIN_EMAIL
        self.assertEqual(self.client.post('/api/admin/demo-account', json={'profession': 'barber'}).status_code, 401)
        first = admin.post('/api/admin/demo-account', json={'profession': 'barber'}).json
        self.assertEqual(first['email'], 'demo.barber@luzi.test')
        c = self.app_mod.app.test_client()
        r = c.post('/api/auth/login', json={'email': first['email'], 'password': first['password']})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json['profession'], 'barber')
        self.assertEqual(len(c.get('/api/students').json), 5)
        self.assertGreater(len(c.get('/api/lessons').json), 10)
        self.assertEqual(c.get('/api/exams').json, [])  # barbers have no exams
        again = admin.post('/api/admin/demo-account', json={'profession': 'barber'}).json  # reset, not duplicate
        self.assertNotEqual(again['password'], first['password'])
        db = sqlite3.connect(os.path.join(self.tmp.name, 'tutor.db'))
        n_users = db.execute("SELECT COUNT(*) FROM users WHERE email='demo.barber@luzi.test'").fetchone()[0]
        n_students = db.execute("SELECT COUNT(*) FROM students WHERE user_id=(SELECT id FROM users WHERE email='demo.barber@luzi.test')").fetchone()[0]
        db.close()
        self.assertEqual((n_users, n_students), (1, 5))

    def test_pricing_coupon_and_signup_plan(self):
        import pricing
        pub = self.client.get('/api/pricing').json
        self.assertEqual([p['id'] for p in pub['plans']], ['basic', 'pro'])
        self.assertNotIn('coupons', pub)  # codes never listed publicly
        code = next(iter(pricing.load()['coupons']))
        ok = self.client.post('/api/coupon', json={'code': code.lower()})
        self.assertEqual((ok.status_code, ok.json['plan'], ok.json['price']), (200, 'pro', 29))
        self.assertEqual(self.client.post('/api/coupon', json={'code': 'NOPE'}).status_code, 404)
        self.assertEqual(self.client.post('/api/coupon', json={'code': code, 'plan': 'basic'}).status_code, 404)
        c = self.app_mod.app.test_client()
        bad = c.post('/api/auth/register', json={'email': 'p0@x.com', 'password': 'secret123', 'plan': 'pro', 'coupon': 'NOPE', 'phone': '0501111111'})
        self.assertEqual(bad.status_code, 400)
        c.post('/api/auth/register', json={'email': 'p1@x.com', 'password': 'secret123', 'plan': 'pro', 'coupon': code, 'phone': '0501111112'})
        c.post('/api/auth/register', json={'email': 'p2@x.com', 'password': 'secret123', 'plan': 'basic', 'phone': '0501111113'})
        db = sqlite3.connect(os.path.join(self.tmp.name, 'tutor.db'))
        rows = dict((e, (pl, cp)) for e, pl, cp in db.execute("SELECT email, plan, coupon FROM users WHERE email IN ('p1@x.com','p2@x.com','p0@x.com')"))
        db.close()
        self.assertEqual(rows, {'p1@x.com': ('pro', code.upper()), 'p2@x.com': ('basic', None)})
        self.assertEqual(pricing.price_for('pro', code), 29)
        self.assertEqual(pricing.price_for('basic', code), 19)  # a pro-only code doesn't discount basic
        admin = self.app_mod.app.test_client()
        with admin.session_transaction() as sess:
            sess['user_id'], sess['user_email'] = 'adm', self.app_mod.ADMIN_EMAIL
        users = {u['email']: u['monthlyPrice'] for u in admin.get('/api/admin/users').json}
        self.assertEqual((users.get('p1@x.com'), users.get('p2@x.com')), (29, 19))

    def admin_client(self):
        admin = self.app_mod.app.test_client()
        with admin.session_transaction() as sess:
            sess['user_id'], sess['user_email'] = 'adm', self.app_mod.ADMIN_EMAIL
        return admin

    def test_admin_instagram_card_and_push_endpoint(self):
        c = self.app_mod.app.test_client()
        self.assertEqual(c.get('/api/admin/instagram').status_code, 401)
        admin = self.admin_client()
        self.assertEqual(admin.get('/api/admin/instagram').status_code, 200)
        self.assertIn('lastDone', admin.post('/api/admin/instagram').json)
        self.assertEqual(c.get('/api/push/instagram-reminder?token=bad').status_code, 401)
        # right after "done" (and not Sunday morning anyway) there is nothing to send
        self.assertEqual(c.get(f'/api/push/instagram-reminder?token={self.app_mod.CRON_SECRET}').json['subscriptions'], [])

    def test_invoicing_setting_and_payment_update(self):
        c = self.app_mod.app.test_client()
        r = c.post('/api/auth/register', json={'email': 'inv@x.com', 'password': 'secret123', 'name': 'נעה', 'phone': '0521111111'})
        self.assertEqual(r.status_code, 201)
        self.assertFalse(r.json['invoicing']['enabled'])          # off by default
        r = c.put('/api/account', json={'invoicing': {'enabled': True, 'docType': 'קבלה', 'siteName': 'חשבונית ירוקה', 'siteUrl': 'javascript:x'}})
        self.assertEqual((r.json['invoicing']['enabled'], r.json['invoicing']['siteUrl']), (True, ''))
        self.assertTrue(c.get('/api/auth/me').json['invoicing']['enabled'])   # persisted
        self.assertEqual(c.post('/api/payments', json={'id': 'p1', 'studentId': 's1', 'date': '2026-10-01', 'amount': 300}).status_code, 201)
        self.assertEqual(c.put('/api/payments/p1', json={'id': 'p1', 'studentId': 's1', 'date': '2026-10-01', 'amount': 300, 'receiptAmount': 300, 'receiptNo': '17'}).status_code, 200)
        self.assertEqual(c.get('/api/payments').json[0]['receiptAmount'], 300)

    def test_ontime_cron_endpoint_needs_secret_and_known_job(self):
        c = self.client
        self.assertEqual(c.get('/api/cron/run/lessons').status_code, 401)
        tok = self.app_mod.CRON_SECRET
        self.assertEqual(c.get(f'/api/cron/run/nope?token={tok}').status_code, 404)
        calls = []
        orig = self.app_mod.trigger_github_workflow
        self.app_mod.trigger_github_workflow = lambda wf, inputs: (calls.append(wf) or (True, None))
        try:
            r = c.get(f'/api/cron/run/lessons?token={tok}')
        finally:
            self.app_mod.trigger_github_workflow = orig
        self.assertEqual(r.status_code, 200)
        self.assertEqual(calls, ['daily-lesson-reminders.yml'])

    def test_landing_is_seo_ready(self):
        c = self.app_mod.app.test_client()
        html = c.get('/welcome', headers={'Host': 'luzi.example.com', 'X-Forwarded-Proto': 'https'}).get_data(as_text=True)
        self.assertNotIn('__BASE__', html)
        self.assertIn('<link rel="canonical" href="https://luzi.example.com/welcome">', html)
        self.assertIn('application/ld+json', html)
        self.assertIn('חינם', html)
        robots = c.get('/robots.txt', headers={'Host': 'luzi.example.com'}).get_data(as_text=True)
        self.assertIn('Disallow: /api/', robots)
        self.assertIn('Sitemap: https://luzi.example.com/sitemap.xml', robots)
        self.assertEqual(c.get('/googlebeb2b8f9cf50fb69.html').get_data(as_text=True), 'google-site-verification: googlebeb2b8f9cf50fb69.html')
        sm = c.get('/sitemap.xml', headers={'Host': 'luzi.example.com'})
        self.assertIn('https://luzi.example.com/welcome', sm.get_data(as_text=True))
        self.assertEqual(sm.mimetype, 'application/xml')

    def test_brand_has_a_contact_email(self):
        import verticals
        self.assertIn('@', verticals.brand()['contactEmail'])

    def test_signup_needs_a_phone_and_starts_on_the_free_plan(self):
        c = self.app_mod.app.test_client()
        r = c.post('/api/auth/register', json={'email': 'nophone@x.com', 'password': 'secret123', 'plan': 'pro'})
        self.assertEqual(r.status_code, 400)
        r = c.post('/api/auth/register', json={'email': 'trial@x.com', 'password': 'secret123', 'name': 'נועה לוי', 'plan': 'pro', 'phone': '+972 52-123-4567'})
        self.assertEqual(r.status_code, 201)
        sub = r.json['subscription']
        self.assertEqual((sub['state'], sub['limit'], sub['planName'], sub['price']), ('limited', 2, 'פרו', 39))
        self.assertEqual(c.get('/api/students').status_code, 200)
        db = sqlite3.connect(os.path.join(self.tmp.name, 'tutor.db'))
        self.assertEqual(db.execute("SELECT phone FROM users WHERE email='trial@x.com'").fetchone()[0], '0521234567')
        db.close()
        # the founding user (no free-plan marker, no payment) is never capped
        old = self.app_mod.app.test_client()
        self.assertEqual(old.post('/api/auth/login', json={'email': 'old@x.com', 'password': 'secret123'}).json['subscription']['state'], 'free')

    def test_free_plan_caps_clients_until_a_payment_is_recorded(self):
        c = self.app_mod.app.test_client()
        c.post('/api/auth/register', json={'email': 'late@x.com', 'password': 'secret123', 'name': 'דנה', 'plan': 'pro', 'phone': '0541234567'})
        db = sqlite3.connect(os.path.join(self.tmp.name, 'tutor.db'))
        user_id = db.execute("SELECT id FROM users WHERE email='late@x.com'").fetchone()[0]
        db.close()
        self.assertEqual(c.get('/api/students').status_code, 200)              # never locked
        for i in (1, 2):
            self.assertEqual(c.post('/api/students', json={'id': f's{i}', 'name': 'x'}).status_code, 201)
        r = c.post('/api/students', json={'id': 's3', 'name': 'x'})            # the third client hits the cap
        self.assertEqual((r.status_code, r.json['error'], r.json['subscription']['state']), (402, 'limit', 'limited'))
        self.assertEqual(len(c.get('/api/students').json), 2)
        self.assertEqual(c.get('/api/auth/me').json['subscription']['state'], 'limited')
        # "I want to continue" → admin message (+ push text)
        self.assertTrue(c.post('/api/subscription/request', json={'message': 'אשמח לשנתי'}).json['ok'])
        admin = self.admin_client()
        msg = next(m for m in admin.get('/api/admin/contact-messages').json if m['kind'] == 'subscription')
        self.assertIn('0541234567', msg['contact'])
        self.assertIn('אשמח לשנתי', msg['message'])
        notice = c.get(f"/api/push/contact-notice?token={self.app_mod.CRON_SECRET}&message_id={msg['id']}").json
        self.assertEqual(notice['title'], '💳 בקשה להמשך מנוי')
        # Bit payment request text uses the admin's settings
        admin.put('/api/admin/billing-settings', json={'payLink': 'bit.ly/luzi', 'bitPhone': '050-0000000'})
        pr = admin.get(f'/api/admin/users/{user_id}/payment-request').json
        self.assertEqual(pr['phone'], '0541234567')
        self.assertIn('https://bit.ly/luzi', pr['text'])
        self.assertIn('₪39', pr['text'])
        # the admin records a yearly payment → unlocked for 12 months
        self.assertEqual(admin.post(f'/api/admin/users/{user_id}/subscription', json={'action': 'payment', 'amount': ''}).status_code, 400)
        r = admin.post(f'/api/admin/users/{user_id}/subscription', json={'action': 'payment', 'amount': 290, 'period': 'year', 'paidAt': '2026-10-19'})
        self.assertEqual((r.json['subscription']['state'], r.json['subscription']['paidUntil']), ('active', '2027-10-18'))
        self.assertEqual(r.json['billing'][0]['amount'], 290)
        self.assertEqual(c.post('/api/students', json={'id': 's3', 'name': 'x'}).status_code, 201)   # unlimited once paid
        self.assertEqual(c.post(f'/api/admin/users/{user_id}/subscription', json={'action': 'free'}).status_code, 403)
        self.assertEqual(admin.post(f'/api/admin/users/{user_id}/subscription', json={'action': 'free'}).json['subscription']['state'], 'free')

    def test_contact_form_stores_and_notifies_admin(self):
        c = self.app_mod.app.test_client()
        self.assertEqual(c.post('/api/contact', json={'name': '', 'contact': '0501234567'}).status_code, 400)
        self.assertEqual(c.post('/api/contact', json={'name': 'רונית', 'contact': '12'}).status_code, 400)
        self.assertEqual(c.post('/api/contact', json={'name': 'בוט', 'contact': 'spam@x.com', 'website': 'x'}).status_code, 200)
        r = c.post('/api/contact', json={'name': 'רונית', 'contact': '050-1234567', 'message': 'כמה עולה?'})
        self.assertEqual(r.status_code, 200)
        admin = self.app_mod.app.test_client()
        with admin.session_transaction() as sess:
            sess['user_id'], sess['user_email'] = 'adm', self.app_mod.ADMIN_EMAIL
        msgs = admin.get('/api/admin/contact-messages').json
        self.assertEqual([m['name'] for m in msgs], ['רונית'])  # the honeypot one was dropped
        self.assertEqual(c.get('/api/admin/contact-messages').status_code, 401)
        notice = c.get(f"/api/push/contact-notice?token={self.app_mod.CRON_SECRET}&message_id={msgs[0]['id']}").json
        self.assertIn('050-1234567', notice['body'])
        self.assertEqual(c.get(f"/api/push/contact-notice?token=bad&message_id={msgs[0]['id']}").status_code, 401)
        admin.put(f"/api/admin/contact-messages/{msgs[0]['id']}", json={'handled': True})
        self.assertEqual(admin.get('/api/admin/contact-messages').json[0]['handled'], 1)

    def test_contact_rate_limit(self):
        import landing_contact
        hits = {}
        self.assertTrue(all(landing_contact.allow(hits, '1.2.3.4', now=100 + i) for i in range(landing_contact.RATE_LIMIT)))
        self.assertFalse(landing_contact.allow(hits, '1.2.3.4', now=200))
        self.assertTrue(landing_contact.allow(hits, '1.2.3.4', now=100 + landing_contact.RATE_WINDOW + 10))

    def test_landing_page_and_assets(self):
        r = self.client.get('/welcome')
        self.assertEqual(r.status_code, 200)
        self.assertIn('/api/pricing', r.get_data(as_text=True))
        self.assertEqual(self.client.get('/landing/dashboard.jpg').status_code, 200)

    def test_public_vertical_list_and_js(self):
        r = self.client.get('/api/verticals')
        ids = [v['id'] for v in r.json['verticals']]
        self.assertEqual(r.json['default'], 'tutor')
        self.assertEqual(ids[0], 'tutor')  # current profession is listed first
        self.assertIn('barber', ids)
        js = self.client.get('/vertical.js')
        self.assertEqual(js.status_code, 200)
        self.assertIn('setVertical', js.get_data(as_text=True))


if __name__ == '__main__':
    unittest.main()
