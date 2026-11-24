"""Exercise the real window key handler without requiring a display or GTK."""
import ast
from enum import IntFlag
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock


class Mod(IntFlag):
    CONTROL_MASK = 1
    SHIFT_MASK = 2
    ALT_MASK = 4
    SUPER_MASK = 8
    META_MASK = 16
    HYPER_MASK = 32


class KeyboardTests(unittest.TestCase):
    def setUp(self):
        tree = ast.parse(Path('src/writing_assist/ui/window.py').read_text())
        handler = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == '_on_key_pressed')
        handler.returns = None
        for arg in handler.args.args:
            arg.annotation = None
        keys = {n.attr for n in ast.walk(handler) if isinstance(n, ast.Attribute) and n.attr.startswith('KEY_')}
        self.gdk = SimpleNamespace(ModifierType=Mod, **{k: ord(k[4:]) if len(k[4:]) == 1 else 1000+i for i,k in enumerate(sorted(keys))})
        ns = {'Gdk': self.gdk, 'MODES': [('grammar', ''), ('style', ''), ('summarize', ''), ('compose', '')]}
        exec(compile(ast.fix_missing_locations(ast.Module(body=[handler], type_ignores=[])), '<handler>', 'exec'), ns)
        self.handler = ns['_on_key_pressed']
        self.window = Mock(_active_mode='compose', _primary_result_text='result')

    def press(self, key, state):
        return self.handler(self.window, None, getattr(self.gdk, 'KEY_'+key), 0, state)

    def test_focus_and_import(self):
        self.assertTrue(self.press('l', Mod.CONTROL_MASK))
        self.window._compose_view.grab_focus.assert_called_once()
        self.assertTrue(self.press('V', Mod.CONTROL_MASK | Mod.SHIFT_MASK))
        self.window.refresh_from_selection.assert_called_once_with(show_toast=True)

    def test_help_and_existing_shortcuts(self):
        self.assertTrue(self.press('question', Mod.CONTROL_MASK | Mod.SHIFT_MASK))
        self.window.show_shortcut_help.assert_called_once()
        self.assertTrue(self.press('Return', Mod.CONTROL_MASK))
        self.window.run_active_mode.assert_called_once()
        self.assertTrue(self.press('C', Mod.CONTROL_MASK | Mod.SHIFT_MASK))
        self.window._copy_text.assert_called_once_with('result')
        self.assertTrue(self.press('2', Mod.CONTROL_MASK))
        self.window.set_mode.assert_called_once_with('style')

    def test_extra_modifiers_and_native_paste_pass_through(self):
        for modifier in (Mod.ALT_MASK, Mod.SUPER_MASK, Mod.META_MASK, Mod.HYPER_MASK):
            self.assertFalse(self.press('l', Mod.CONTROL_MASK | modifier))
        self.assertFalse(self.press('v', Mod.CONTROL_MASK))
        self.assertFalse(self.press('Return', Mod.CONTROL_MASK | Mod.SHIFT_MASK))
