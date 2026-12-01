using System;
using System.Collections.Generic;

namespace Fixture
{
    public class Sample
    {
        public int Greet()
        {
            var names = new List<string>();
            Console.WriteLine("hi");
            return names.Count;
        }
    }

    public interface IRunner
    {
        void Run();
    }
}
