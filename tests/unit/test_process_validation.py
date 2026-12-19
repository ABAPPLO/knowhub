"""流程校验（FR-6.4 / AC-14 逻辑）与角色门（AC-6 逻辑）。"""

from __future__ import annotations

import pytest

from knowhub.core.errors import AppError
from knowhub.services.auth import ROLE_ORDER, role_at_least
from knowhub.services.processes import validate_steps


class TestStepValidation:
    def test_duplicate_seq_rejected_with_code(self):
        with pytest.raises(AppError) as err:
            validate_steps(
                [{"seq": 1, "name": "a"}, {"seq": 2, "name": "b"}, {"seq": 1, "name": "c"}]
            )
        assert err.value.code == "DUPLICATE_STEP_ORDER"
        assert err.value.details["duplicate_seq"] == [1]
        assert err.value.status_code == 422

    def test_unique_seq_ok(self):
        validate_steps([{"seq": 1, "name": "a"}, {"seq": 2, "name": "b"}])

    def test_empty_steps_rejected(self):
        with pytest.raises(AppError) as err:
            validate_steps([])
        assert err.value.code == "VALIDATION_ERROR"


class TestRoleGate:
    def test_hierarchy(self):
        assert ROLE_ORDER["reader"] < ROLE_ORDER["curator"] < ROLE_ORDER["admin"]

    @pytest.mark.parametrize(
        "role,required,ok",
        [
            ("reader", "reader", True),
            ("reader", "curator", False),
            ("reader", "admin", False),
            ("curator", "reader", True),
            ("curator", "curator", True),
            ("curator", "admin", False),
            ("admin", "reader", True),
            ("admin", "curator", True),
            ("admin", "admin", True),
        ],
    )
    def test_role_at_least(self, role, required, ok):
        assert role_at_least(role, required) is ok

    def test_unknown_role_denied(self):
        assert role_at_least("hacker", "reader") is False
