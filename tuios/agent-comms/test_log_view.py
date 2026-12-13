"""Log arrivals, queue/playback states, reconnects, and silent event subscription."""
import asyncio
import io
import json
import time
from unittest.mock import patch

import agent_comms as app
import history_view as h
from test_history import record
from test_agent_comms import Fixture, write_config


class LogTests(Fixture):
    def presentation(self, *members):
        return {'trees': {'team': {'owner': 'Owner', 'nodes': [
            {'id': str(i), 'agent': name} for i, name in enumerate(members)]}}}

    def test_tree_filter_matches_either_agent_endpoint_and_filters_live_metadata(self):
        messages = [
            record('outbound', name='Alice', uid='out', recipient={'kind': 'agent', 'name': 'Outside'}),
            record('inbound', name='Outside', uid='in', recipient={'kind': 'agent', 'name': 'aLiCe'}),
            record('unrelated', name='Outside', uid='other', recipient={'kind': 'agent', 'name': 'Elsewhere'}),
            record('user names are not agents', name='Outside', uid='user', recipient={'kind': 'user', 'name': 'Alice'}),
            record('owner is not automatically a member', name='Owner', uid='owner'),
            record('legacy sender', name='ALICE', uid='legacy'),
            record('legacy invalid recipient', name='Outside', uid='invalid', recipient='Alice'),
        ]
        view = h.LogView(color=False, tree_filter='team')
        response = {'presentation': self.presentation('Alice'), 'message': messages[2],
                    'queued': [{'uid': 'in', 'name': 'Outside'}, {'uid': 'other', 'name': 'Outside'}]}
        view.receive(messages, response, 0, snapshot=True)
        self.assertEqual([m['uid'] for m in view.messages], ['out', 'in', 'legacy'])
        self.assertEqual([m['uid'] for m in view.queued], ['in'])
        self.assertIsNone(view.message)
        output = '\n'.join(view.render(100, 25, 0))
        self.assertIn('log · team', output)
        self.assertIn('inbound', output)
        self.assertNotIn('unrelated', output)
        self.assertNotIn('speaking', output)
        response['message'] = dict(messages[1], phase='displaying')
        view.receive(messages, response, 1)
        self.assertEqual(view.message['uid'], 'in')

    def test_tree_filter_membership_refresh_missing_tree_and_offline_history(self):
        messages = [record('Alice only', name='Alice', uid='a'), record('Bob only', name='Bob', uid='b')]
        view = h.LogView(color=False, tree_filter='team')
        view.receive(messages, {'presentation': self.presentation('Alice')}, 0)
        self.assertEqual([m['uid'] for m in view.messages], ['a'])
        view.receive(messages, {'presentation': self.presentation('Bob')}, 1)
        self.assertEqual([m['uid'] for m in view.messages], ['b'])
        self.assertFalse(view.animating(1), 'membership changes are not new message arrivals')
        view.disconnect()
        self.assertIn('Bob only', '\n'.join(view.render(100, 10, 2)))
        self.assertNotIn('Alice only', '\n'.join(view.render(100, 10, 2)))
        view.receive(messages, {'presentation': {'trees': {}}}, 3)
        self.assertEqual(view.messages, [])
        self.assertIn('Waiting for tree team', '\n'.join(view.render(100, 10, 3)))
        view.receive(messages, {'presentation': self.presentation('Alice')}, 4)
        self.assertEqual([m['uid'] for m in view.messages], ['a'])

    def test_tree_filter_is_log_only_and_has_a_valid_tree_name(self):
        for args in (('--tree-filter', 'team'), ('--view', 'convo', '--tree-filter', 'team'),
                     ('--view', 'tree', '--tree-filter', 'team'), ('--view', 'log', '--tree-filter', 'bad/name')):
            result = self.cli('watch', *args)
            self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.paths.state.exists())

    def test_first_live_arrival_animates_but_snapshots_and_duplicates_do_not(self):
        view = h.LogView(color=False)
        view.update([], 0, snapshot=True)
        message = record('hello', uid='first')
        view.receive([message], {'message':None, 'queued':[{'uid':'first'}]}, 1)
        self.assertTrue(view.animating(1))
        view.receive([message], {'message':None, 'queued':[{'uid':'first'}]}, 2)
        self.assertFalse(view.animating(2))
        self.assertIn('[queued]', '\n'.join(view.render(70,12,2)))
        current = dict(message, phase='displaying', started_at=2, duration=2)
        view.receive([message], {'message':current, 'queued':[]}, 2)
        early = view.render(70,12,2)
        late = view.render(70,12,3)
        self.assertIn('[▶ speaking]', '\n'.join(early))
        self.assertNotEqual(early, late, 'playback progress is dynamic')
        view.disconnect()
        self.assertIn('offline', view.render(70,12,4)[0])
        self.assertIn('hello', '\n'.join(view.render(70,12,4)))
        view.receive([message, record('caught up', uid='second')], {'message':None}, 5, snapshot=True)
        self.assertFalse(view.animating(5))
        for width,height in ((1,1),(8,2),(40,10)):
            self.assertEqual(len(view.render(width,height,5)),height)

    def test_log_receives_acceptance_and_lifecycle_and_recovers_after_restart(self):
        write_config(self.paths.config, 'display_seconds = 0.3\n[user]\nname = "Oli"\n')
        sender = self.sender('Alice')
        process, _ = self.start_server()
        output = io.StringIO()
        async def until(predicate):
            deadline = time.monotonic() + 4
            while not predicate():
                if time.monotonic() > deadline:
                    self.fail('log watcher did not receive expected update: ' + output.getvalue()[-1500:])
                await asyncio.sleep(.03)
        async def run():
            task = asyncio.create_task(app.watch_log(self.paths, color=False, animate=False,
                                                     size=lambda:(90,24), writer=output))
            try:
                await until(lambda: '○ idle' in output.getvalue())
                for text in ('first arrival', 'second arrival'):
                    _, stream = await asyncio.to_thread(self.request, 'send', **sender, msg=text)
                    self.assertTrue(json.loads(await asyncio.to_thread(stream.readline))['ok'])
                await until(lambda: 'second arrival' in output.getvalue() and '[queued]' in output.getvalue())
                await until(lambda: '[▶ speaking]' in output.getvalue())
                process.terminate()
                await asyncio.to_thread(process.wait, 5)
                await until(lambda: 'offline' in output.getvalue())
                output.seek(0); output.truncate()
                await asyncio.to_thread(self.start_server)
                await until(lambda: '○ idle' in output.getvalue())
                self.assertIn('first arrival', output.getvalue())
                self.assertIn('second arrival', output.getvalue())
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
        with patch.object(app, 'watcher_speech', side_effect=AssertionError('log must be silent')), \
                patch.object(app.speech, 'play_live', side_effect=AssertionError('no playback')):
            asyncio.run(run())

    def test_log_participates_in_watcher_reload(self):
        async def run():
            async def log(*a, **k):
                await asyncio.Future()
            with patch.object(app, 'watch_log', side_effect=log), \
                    patch.object(app, 'watcher_revision', side_effect=['before','after']):
                self.assertTrue(await app.watch(self.paths, color=False, width=80, view='log'))
        asyncio.run(run())

    def test_live_tree_filter_includes_outside_sender_and_excludes_unrelated_messages(self):
        write_config(self.paths.config, 'display_seconds = 0.2\n[user]\nname = "Oli"\n')
        alice, bob, cleo = (self.sender(name) for name in ('Alice', 'Bob', 'Cleo'))
        self.start_server()
        _, stream = self.request('tree', action='set', tree_name='team',
                                 nodes=[{'id': 'member', 'agent': 'Alice'}], pane_env=alice['pane_env'])
        self.assertTrue(json.loads(stream.readline())['ok'])
        output = io.StringIO()
        async def until(predicate):
            deadline = time.monotonic() + 4
            while not predicate():
                if time.monotonic() > deadline:
                    self.fail('filtered log did not update')
                await asyncio.sleep(.03)
        async def run():
            task = asyncio.create_task(app.watch_log(self.paths, color=False, animate=False, tree_filter='team',
                                                     size=lambda: (100, 30), writer=output))
            try:
                await until(lambda: 'log · team' in output.getvalue())
                for sender, recipient, text in ((bob, 'Cleo', 'unrelated payload'),
                                                (alice, 'user', 'outbound payload'),
                                                (bob, 'Alice', 'inbound payload')):
                    _, stream = await asyncio.to_thread(self.request, 'send', **sender, msg=text,
                                                        display_recipient=recipient)
                    self.assertTrue(json.loads(await asyncio.to_thread(stream.readline))['ok'])
                await until(lambda: 'outbound payload' in output.getvalue() and 'inbound payload' in output.getvalue())
                self.assertNotIn('unrelated payload', output.getvalue())
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
        with patch.object(app, 'watcher_speech', side_effect=AssertionError('filtered log must be silent')):
            asyncio.run(run())
