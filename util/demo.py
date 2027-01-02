"""Run the same offline controller checks as the installer."""

from util.checks import check_bands, check_forecast, check_recovery


if __name__ == "__main__":
    check_bands()
    check_forecast()
    check_recovery()
    print("Checks passed. No commands sent.")
