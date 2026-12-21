### Every single function that turns off spend is structured this way within each service folder.
### Of course, there are differences because each of the services have different SDKs for turning spend on or off.


LIMIT = 25


def read_spend():
    """Takes nothing. Returns the amount of spend"""
    pass


def too_much(spend, limit):
    """Takes two numbers. Returns true or false."""
    pass


def stop_spend():
    """Takes nothing. Returns nothing. Turns off cloud spend."""
    pass


def main():
    spend = read_spend()
    if too_much(spend, LIMIT):
        stop_spend()


if __name__ == "__main__":
    main()
