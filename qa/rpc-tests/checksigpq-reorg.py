#!/usr/bin/env python3
# Copyright (c) 2026 The Dogecoin Core developers
# Distributed under the MIT software license, see the accompanying
# file COPYING or http://www.opensource.org/licenses/mit-license.php.
"""OP_CHECKSIGPQVERIFY is enforced by the height of the block, on whichever branch the block is:
a spend without a signature is valid in the last block before the height and invalid in the first
at it, and stays valid below the height after a reorganisation back across it."""

from test_framework.test_framework import BitcoinTestFramework
from test_framework.util import *
from test_framework.mininode import CTransaction, FromHex, ToHex
from test_framework.script import CScript
from test_framework.blocktools import create_block, create_coinbase

ACTIVATION = 130

class CheckSigPQReorgTest(BitcoinTestFramework):
    def __init__(self):
        super().__init__()
        self.setup_clean_chain = True
        self.num_nodes = 1

    def setup_network(self, split=False):
        self.nodes = start_nodes(1, self.options.tmpdir, [["-checksigpqheight=%d" % ACTIVATION]])
        self.is_network_split = False

    def block(self, txs):
        node = self.nodes[0]
        tip = node.getblock(node.getbestblockhash())
        block = create_block(int(tip['hash'], 16), create_coinbase(tip['height'] + 1), tip['time'] + 1)
        block.vtx.extend(txs)
        block.hashMerkleRoot = block.calc_merkle_root()
        block.solve()
        return block

    def run_test(self):
        node = self.nodes[0]
        node.generate(ACTIVATION - 10)
        key = node.pqkeygen('mldsa44')
        txid = node.sendtoaddress(key['address'], 100)
        node.generate(ACTIVATION - 2 - node.getblockcount())
        assert_equal(node.getblockcount(), ACTIVATION - 2)
        vout = [o['n'] for o in node.getrawtransaction(txid, 1)['vout'] if o['scriptPubKey'].get('addresses') == [key['address']]][0]
        raw = node.createrawtransaction([{'txid': txid, 'vout': vout}], {node.getnewaddress(): 99})
        signed = FromHex(CTransaction(), node.pqsignrawtransaction(raw, 0, 'mldsa44', key['pubkey'], key['seckey']))
        signed.rehash()

        # the same spend with its signature zeroed
        unsigned = FromHex(CTransaction(), raw)
        pushes = list(CScript(signed.vin[0].scriptSig))
        nsig = len(pushes) - (len(key['pubkey']) // 2 + 519) // 520 - 1
        unsigned.vin[0].scriptSig = bytes(CScript([bytes(len(p)) for p in pushes[:nsig]] + pushes[nsig:]))
        unsigned.rehash()

        # at the last height before activation the opcode does nothing, so the block is valid
        below = self.block([unsigned])
        assert_equal(node.submitblock(ToHex(below)), None)
        assert_equal(node.getbestblockhash(), below.hash)
        assert_equal(node.getblockcount(), ACTIVATION - 1)

        # on another branch the output is unspent at the activation height, where the same block content is invalid
        node.invalidateblock(below.hash)
        assert_equal(node.getblockcount(), ACTIVATION - 2)
        empty = node.generate(1)[0]
        at = self.block([unsigned])
        assert node.submitblock(ToHex(at)) is not None
        assert_equal(node.getbestblockhash(), empty)

        # and the signed spend is valid there
        at = self.block([signed])
        assert_equal(node.submitblock(ToHex(at)), None)
        assert_equal(node.getbestblockhash(), at.hash)
        assert_equal(node.getblockcount(), ACTIVATION)

        # back across the height: the branch that spent without a signature below it is valid again
        node.invalidateblock(empty)
        assert_equal(node.getblockcount(), ACTIVATION - 2)
        node.reconsiderblock(below.hash)
        assert_equal(node.getbestblockhash(), below.hash)
        node.generate(2)
        assert_equal(node.getblockcount(), ACTIVATION + 1)
        assert_equal(node.getrawtransaction(unsigned.hash, 1)['confirmations'], 3)

if __name__ == '__main__':
    CheckSigPQReorgTest().main()
