'use strict';
// Compatibility resource for source checkouts and installed wheels.
const fs=require('node:fs'),path=require('node:path');
const candidates=[path.resolve(__dirname,'../../llm_backend/adapters/zcode_rate_limit.cjs'),path.resolve(__dirname,'../llm_backend/adapters/zcode_rate_limit.cjs')];
const target=candidates.find(p=>fs.existsSync(p));
if(!target)throw new Error('Packaged llm_backend resource is missing');
module.exports=require(target);
