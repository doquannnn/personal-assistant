import unittest

import night


class AgentEnv(unittest.TestCase):
    def test_keeps_only_the_sign_in_token(self):
        env = night.agent_env({"PATH": "/bin", "CLAUDECODE": "1", "CLAUDE_CODE_ENTRYPOINT": "cli", "CLAUDE_CODE_OAUTH_TOKEN": "t"})
        self.assertEqual(env, {"PATH": "/bin", "CLAUDE_CODE_OAUTH_TOKEN": "t"})


if __name__ == "__main__":
    unittest.main()
