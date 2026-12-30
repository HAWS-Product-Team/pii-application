from failure_catalog import FAILURES
from upload_watcher.error_catalog import FAILURES as LEGACY_FAILURES


def test_shared_catalog_preserves_failure_contract():
    assert FAILURES == {
        "UPLOAD_EXPIRED": {
            "code": "UPLOAD_EXPIRED",
            "message": "Your upload expired before all the files arrived. Please start a new upload with all of your PDFs.",
            "userActionable": True,
        },
        "NO_VALID_INPUTS": {
            "code": "NO_VALID_INPUTS",
            "message": "We couldn't find any purchases in the files you uploaded. Please upload Amazon order history pages saved as PDFs.",
            "userActionable": True,
        },
        "INSUFFICIENT_DATA": {
            "code": "INSUFFICIENT_DATA",
            "message": "There isn't enough purchase history to calculate your inflation. Please upload at least four months in a row, with a purchase in each month.",
            "userActionable": True,
        },
        "PROCESSING_FAILED": {
            "code": "PROCESSING_FAILED",
            "message": "Something went wrong on our end. Please start a new upload to try again.",
            "userActionable": False,
        },
    }
    assert LEGACY_FAILURES is FAILURES