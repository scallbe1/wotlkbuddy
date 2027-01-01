"""Only the known commands are typed into the chat."""
import unittest

from wotlkbuddy.questing.interaction import KeyboardQuestInput


class TypedCommandTests(unittest.TestCase):
    def test_only_allowlisted_trainer_close_command_is_sent(self):
        driver = KeyboardQuestInput.__new__(KeyboardQuestInput)
        pressed = []
        driver._tap = lambda code, shifted=False, typing=False: pressed.append(code)
        driver.chat('/click ClassTrainerFrameCloseButton')
        self.assertGreater(len(pressed), 2)
        pressed.clear()
        with self.assertRaisesRegex(ValueError, 'Only verified quest-targeting'):
            driver.chat('/click ClassTrainerFrameCloseButton;print(1)')
        self.assertEqual(pressed, [])


if __name__ == '__main__':
    unittest.main()
