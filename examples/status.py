"""Read a monitor's serial state without changing it."""

import argparse

import pvm_serial


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", help="Model name, such as PVM-1953MD")
    parser.add_argument("port", help="Serial device")
    args = parser.parse_args()
    with pvm_serial.model(args.model)(args.port) as monitor:
        print(monitor.get_status())
        print(monitor.get_picture_settings())


if __name__ == "__main__":
    main()
