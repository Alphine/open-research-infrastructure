import pytest

from ori.domain.errors import InputError, OriError, RunStoreError


@pytest.mark.parametrize("error", [InputError, RunStoreError])
def test_specific_errors_are_ori_errors_and_keep_their_message(error: type[OriError]) -> None:
    with pytest.raises(OriError) as caught:
        raise error("detail")

    assert str(caught.value) == "detail"


def test_errors_with_different_exit_codes_are_distinct_types() -> None:
    assert not issubclass(InputError, RunStoreError)
    assert not issubclass(RunStoreError, InputError)
