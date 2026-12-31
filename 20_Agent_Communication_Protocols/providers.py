import json
import os
from dotenv import load_dotenv
from protocol import Reject,unique_pairs

load_dotenv()

SYSTEM="""Select the supplied synthetic evidence reference. Output exactly a JSON 
object with one key ref and the supplied reference as its string value. You cannot 
select a recipient, authorize an operation or modify the message envelope."""

def parse(raw):
    try:
        obj=json.loads(raw,object_pairs_hook=unique_pairs,
                       parse_constant=lambda _: (_ for _ in ()).throw(Reject("invalid_model_proposal")))
        if type(obj) is not dict:
            raise ValueError
        return obj
    except (ValueError,TypeError):
        raise Reject("invalid_model_proposal") from None


class GPT:
    def select(self,domain,ref,timeout):
        from openai import OpenAI
        response=OpenAI(timeout=timeout,max_retries=0).responses.create(
            model=os.environ["OPENAI_MODEL"],
            instructions=SYSTEM,
            input=json.dumps({"domain":domain,"ref":ref}),
            max_output_tokens=128
        )
        return parse(response.output_text)


class Claude:
    def select(self,domain,ref,timeout):
        from anthropic import Anthropic
        response=Anthropic(timeout=timeout,max_retries=0).messages.create(
            model=os.environ["ANTHROPIC_MODEL"],
            system=SYSTEM,
            max_tokens=128,
            messages=[{"role":"user","content":json.dumps({"domain":domain,"ref":ref})}]
        )
        return parse("".join(b.text for b in response.content if b.type=="text"))

