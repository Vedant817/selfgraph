pragma solidity ^0.8.0;

import "./Base.sol";

contract Sample {
    uint256 private count;

    function greet() public view returns (uint256) {
        return total();
    }

    function total() internal view returns (uint256) {
        return count;
    }
}
