import pytest

from src.identity.schema import CreateUser


@pytest.fixture
def user_sample():
    return CreateUser("David Lynch",
                      "101922",
                      "aroomtodream@gmail.com",
                      "FishInThePercolator"
                      )
