"""用独立 Git 工作树在冻结旧代码上取材，回主树验证旧账与本季归属。

这是题面选定的交付方式：从"已有季外报告回查"和"共认见证短测"两条取材，
确保素材产自功能分支之前的快照，而非被测的新代码。
"""

from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from verify.verify_worktree import main  # noqa: E402


class WorktreeVerification(unittest.TestCase):
    def test_frozen_worktree_sources_and_cross_checks_ledger(self):
        self.assertEqual(main(), 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
