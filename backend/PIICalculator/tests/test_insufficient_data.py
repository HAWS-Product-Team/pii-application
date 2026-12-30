import pandas as pd
import pytest

from piicalculator.errors import PIICalculatorError
from piicalculator.lambda_handler import handler


EVENT = {"input-s3-uri": "s3://input/123/in.csv",
         "output-s3-uri": "s3://output/123/out.json"}


@pytest.mark.parametrize("months", [[1, 2, 3], [1, 2, 3, 5]])
@pytest.mark.parametrize("write_fails", [False, True])
def test_handler_insufficient_data_type(mocker, months, write_fails):
    from piicalculator.errors import InsufficientDataError

    rows = [
        {"date": f"2024-{month:02d}-01", "item_description": "item",
         "total_price": 100, "category": "Housing"}
        for month in months
    ]
    mocker.patch("pandas.read_csv", return_value=pd.DataFrame(rows))
    write = mocker.patch("piicalculator.lambda_handler.write_json",
                         side_effect=OSError("write failed") if write_fails else None)
    with pytest.raises(InsufficientDataError, match="too little data") as exc:
        handler(EVENT, None)
    assert isinstance(exc.value, PIICalculatorError)
    write.assert_called_once()
    assert write.call_args.args[0]["message"] == str(exc.value)


def test_handler_missing_columns_is_not_insufficient_data(mocker):
    from piicalculator.errors import InsufficientDataError

    mocker.patch("pandas.read_csv", return_value=pd.DataFrame({"date": ["2024-01-01"]}))
    write = mocker.patch("piicalculator.lambda_handler.write_json")
    with pytest.raises(PIICalculatorError, match="Missing required columns") as exc:
        handler(EVENT, None)
    assert type(exc.value) is PIICalculatorError
    assert not isinstance(exc.value, InsufficientDataError)
    write.assert_called_once()